//! Local inference contract for genOS (GO-020).
//!
//! This crate defines the boundary between the trusted orchestrator and a
//! replaceable local model engine, plus a deterministic fake for tests.
//!
//! Design rules (see ARCHITECTURE.md "Inference" and docs/THREAT_MODEL.md):
//!
//! * **Model output is untrusted data.** It is returned as plain text for the
//!   parser/compiler to validate. Nothing here interprets it.
//! * **Bounds are enforced by trusted code, not by the engine.** Every call goes
//!   through [`generate_bounded`], which validates the request against
//!   host-owned [`Limits`], caps streamed output and checks cancellation between
//!   chunks, regardless of what an adapter does.
//! * **Typed errors with no payload echo.** [`EngineError`] never carries model
//!   output or prompt text, so errors are safe to log (control C-12a).
//! * **No network, no async runtime, no dependencies.** The trait is
//!   synchronous and must be called off the UI thread. Cancellation is
//!   cooperative through a [`CancellationToken`] that is shareable across threads.
//!   An async facade can wrap this later without changing the contract.
//!
//! # Accounting contract
//!
//! Each chunk is delivered together with the number of tokens it contains
//! ([`ChunkSink::on_chunk`]), so engines may group tokens. Trusted code
//! enforces, per call:
//!
//! * **Bytes (hard bound, adapter-independent):** the running total of chunk
//!   bytes never exceeds [`Limits::max_output_bytes`]. A chunk that would cross
//!   the limit is rejected whole, and the call fails with
//!   [`EngineError::OutputLimitExceeded`].
//! * **Tokens (adapter-reported):** the running total of *declared* tokens never
//!   exceeds the request's `max_output_tokens`. A chunk whose declared count
//!   would cross the budget is rejected whole, and the call fails with
//!   [`EngineError::TokenBudgetExceeded`]. A non-empty chunk declaring zero
//!   tokens is a protocol violation ([`EngineError::ProtocolViolation`]). Token
//!   counts cannot be verified independently of the engine's tokenizer, so an
//!   adapter that under-reports is still stopped by the byte bound. That bound,
//!   not the token budget, is the security limit.
//!
//! # Cancellation limits
//!
//! Cancellation is cooperative. Trusted code checks the token before the call
//! and on every chunk, and it never returns output after cancellation. It
//! cannot pre-empt an adapter that blocks without yielding chunks or polling
//! the token. Callers must run generation on a worker thread and may abandon
//! it after a host-defined deadline. Adapters are trusted code that is reviewed
//! like the rest of the runtime. Model *output* is never trusted.

use std::collections::VecDeque;
use std::sync::Arc;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};

mod fake;

pub use fake::{FakeEngine, FakeOutcome};

/// Version of this contract. Adapters report the version they implement.
pub const CONTRACT_VERSION: u32 = 0;

/// Cooperative cancellation shared between the caller and the generation.
///
/// Cloning is cheap; all clones observe the same flag.
#[derive(Debug, Clone, Default)]
pub struct CancellationToken(Arc<AtomicBool>);

impl CancellationToken {
    /// Creates a token that is not cancelled.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Requests cancellation. Idempotent.
    pub fn cancel(&self) {
        self.0.store(true, Ordering::SeqCst);
    }

    /// Returns `true` once [`cancel`](Self::cancel) has been called on any clone.
    #[must_use]
    pub fn is_cancelled(&self) -> bool {
        self.0.load(Ordering::SeqCst)
    }
}

/// Host-owned resource limits applied to every generation. Never derived from
/// model output or from the AppSpec.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Limits {
    /// Maximum UTF-8 bytes of `instructions` + `data` combined.
    pub max_prompt_bytes: usize,
    /// Hard ceiling for `GenerationRequest::max_output_tokens`.
    pub max_output_tokens: u32,
    /// Maximum UTF-8 bytes of streamed output; exceeding it fails the call.
    pub max_output_bytes: usize,
}

impl Default for Limits {
    /// Conservative defaults sized for small AppSpecs. The AppSpec size limit is
    /// 256 KiB (docs/APP_SPEC.md), so output is capped at that size.
    fn default() -> Self {
        Self {
            max_prompt_bytes: 64 * 1024,
            max_output_tokens: 8192,
            max_output_bytes: 256 * 1024,
        }
    }
}

/// A single generation request.
///
/// `instructions` (fixed, versioned prompt template text) and `data` (user
/// intent, current spec, imported content) are kept separate so adapters can
/// delimit them. Control C-04a forbids mixing user data into instructions.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GenerationRequest {
    /// Identifier of the versioned prompt template, for provenance.
    pub prompt_template_id: String,
    /// Trusted instruction text from the template.
    pub instructions: String,
    /// Untrusted data section (intent, context).
    pub data: String,
    /// Requested output token budget. Must be `1..=Limits::max_output_tokens`.
    pub max_output_tokens: u32,
}

/// Why a request was rejected before reaching the engine.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InvalidRequest {
    /// `prompt_template_id` is empty.
    MissingTemplateId,
    /// `instructions` is empty.
    EmptyInstructions,
    /// `instructions` + `data` exceeds `Limits::max_prompt_bytes`.
    PromptTooLarge,
    /// `max_output_tokens` is zero or above `Limits::max_output_tokens`.
    OutputTokensOutOfRange,
}

/// Typed generation failures. Carries no prompt or model text.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EngineError {
    /// The request failed validation; the engine was not called.
    InvalidRequest(InvalidRequest),
    /// Cancellation was requested before or during generation.
    Cancelled,
    /// Streamed output exceeded `Limits::max_output_bytes`.
    OutputLimitExceeded,
    /// The engine declared more tokens than the request's budget allows.
    TokenBudgetExceeded,
    /// The engine broke the streaming contract (for example, a non-empty chunk
    /// declaring zero tokens).
    ProtocolViolation,
    /// The engine implements a different [`CONTRACT_VERSION`]; it was not called.
    ContractMismatch {
        /// Version reported by the engine.
        found: u32,
    },
    /// The engine is not provisioned or not ready (for example, no model file).
    Unavailable,
    /// The engine failed internally. `code` is adapter-defined and opaque.
    Internal {
        /// Adapter-specific numeric code, for diagnostics only.
        code: u32,
    },
}

impl core::fmt::Display for EngineError {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        match self {
            Self::InvalidRequest(reason) => write!(f, "invalid generation request: {reason:?}"),
            Self::Cancelled => f.write_str("generation cancelled"),
            Self::OutputLimitExceeded => f.write_str("generation output exceeded byte limit"),
            Self::TokenBudgetExceeded => f.write_str("generation exceeded token budget"),
            Self::ProtocolViolation => f.write_str("inference engine violated streaming contract"),
            Self::ContractMismatch { found } => write!(
                f,
                "inference engine implements contract {found}, expected {CONTRACT_VERSION}"
            ),
            Self::Unavailable => f.write_str("inference engine unavailable"),
            Self::Internal { code } => write!(f, "inference engine internal error {code}"),
        }
    }
}

impl std::error::Error for EngineError {}

/// Why generation finished successfully.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FinishReason {
    /// The model ended its output.
    EndOfOutput,
    /// The token budget was reached; output may be truncated and must still be
    /// validated (it will usually fail parsing, which is the safe outcome).
    TokenBudgetReached,
}

/// Result of a completed generation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GenerationResponse {
    /// Complete untrusted output text.
    pub text: String,
    /// Total tokens declared by the engine across accepted chunks.
    pub tokens: u32,
    /// How generation ended.
    pub finish: FinishReason,
}

/// Static metadata an adapter reports about itself.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EngineInfo {
    /// Contract version implemented; must equal [`CONTRACT_VERSION`].
    pub contract_version: u32,
    /// Engine name, for example `"fake"`.
    pub engine: String,
    /// Model identifier and content hash, for provenance (GO-021).
    pub model_id: String,
    /// Whether the engine emits more than one chunk per call.
    pub streaming: bool,
}

/// What the engine should do after delivering a chunk.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ChunkControl {
    /// Keep generating.
    Continue,
    /// Stop now: cancellation or a limit was hit. The engine must return promptly.
    Stop,
}

/// Receives streamed output chunks from an engine.
pub trait ChunkSink {
    /// Called once per generated chunk. `tokens` is the number of tokens in
    /// `chunk` (at least 1 for a non-empty chunk). See the accounting contract
    /// in the crate docs.
    fn on_chunk(&mut self, chunk: &str, tokens: u32) -> ChunkControl;
}

/// A local model engine adapter.
///
/// Implementations are called only through [`generate_bounded`], which already
/// validated the request. An implementation must:
/// * deliver output through `sink` and stop promptly when it returns
///   [`ChunkControl::Stop`];
/// * poll `cancel` at least between chunks;
/// * never perform network access or execute model output.
pub trait LlmEngine: Send + Sync {
    /// Static engine metadata.
    fn info(&self) -> EngineInfo;

    /// Runs one generation, streaming chunks into `sink`.
    ///
    /// # Errors
    ///
    /// Returns [`EngineError::Unavailable`] or [`EngineError::Internal`] for engine
    /// failures, or [`EngineError::Cancelled`] if it observed cancellation.
    fn generate(
        &self,
        request: &GenerationRequest,
        sink: &mut dyn ChunkSink,
        cancel: &CancellationToken,
    ) -> Result<FinishReason, EngineError>;
}

/// Validates a request against host limits without calling any engine.
///
/// # Errors
///
/// Returns the first [`InvalidRequest`] reason found.
pub fn validate_request(
    request: &GenerationRequest,
    limits: &Limits,
) -> Result<(), InvalidRequest> {
    if request.prompt_template_id.is_empty() {
        return Err(InvalidRequest::MissingTemplateId);
    }
    if request.instructions.is_empty() {
        return Err(InvalidRequest::EmptyInstructions);
    }
    let prompt_bytes = request.instructions.len().checked_add(request.data.len());
    if prompt_bytes.is_none_or(|bytes| bytes > limits.max_prompt_bytes) {
        return Err(InvalidRequest::PromptTooLarge);
    }
    if request.max_output_tokens == 0 || request.max_output_tokens > limits.max_output_tokens {
        return Err(InvalidRequest::OutputTokensOutOfRange);
    }
    Ok(())
}

/// Trusted sink that enforces output bounds and cancellation around any engine.
struct BoundedSink<'a, 'p> {
    text: String,
    tokens: u32,
    max_tokens: u32,
    max_bytes: usize,
    cancel: &'a CancellationToken,
    violation: Option<EngineError>,
    forward: Option<&'p mut dyn ChunkSink>,
}

impl ChunkSink for BoundedSink<'_, '_> {
    fn on_chunk(&mut self, chunk: &str, tokens: u32) -> ChunkControl {
        if self.violation.is_some() {
            return ChunkControl::Stop;
        }
        if self.cancel.is_cancelled() {
            self.violation = Some(EngineError::Cancelled);
            return ChunkControl::Stop;
        }
        if tokens == 0 && !chunk.is_empty() {
            self.violation = Some(EngineError::ProtocolViolation);
            return ChunkControl::Stop;
        }
        // Checked (not saturating) arithmetic: an overflow is itself a budget
        // violation, so a total can never clamp to `u32::MAX` and pass.
        let total_tokens = match self.tokens.checked_add(tokens) {
            Some(total) if total <= self.max_tokens => total,
            _ => {
                self.violation = Some(EngineError::TokenBudgetExceeded);
                return ChunkControl::Stop;
            }
        };
        match self.text.len().checked_add(chunk.len()) {
            Some(total) if total <= self.max_bytes => {}
            _ => {
                self.violation = Some(EngineError::OutputLimitExceeded);
                return ChunkControl::Stop;
            }
        }
        self.text.push_str(chunk);
        self.tokens = total_tokens;
        if let Some(forward) = self.forward.as_mut()
            && forward.on_chunk(chunk, tokens) == ChunkControl::Stop
        {
            self.violation = Some(EngineError::Cancelled);
            return ChunkControl::Stop;
        }
        ChunkControl::Continue
    }
}

/// Runs `engine` under trusted bounds. This is the only supported entry point.
///
/// `progress`, if given, receives each accepted chunk (for UI progress). If it
/// returns [`ChunkControl::Stop`], the generation is treated as cancelled.
/// On any error, partial output is discarded and never returned.
///
/// # Errors
///
/// * [`EngineError::InvalidRequest`] if validation fails (engine not called).
/// * [`EngineError::ContractMismatch`] if the engine reports another contract
///   version (engine not called).
/// * [`EngineError::Cancelled`] if `cancel` fires before or during generation.
/// * [`EngineError::OutputLimitExceeded`] / [`EngineError::TokenBudgetExceeded`] /
///   [`EngineError::ProtocolViolation`] if the engine breaks the accounting
///   contract, even if it ignores [`ChunkControl::Stop`].
/// * Any error the engine itself returns.
pub fn generate_bounded(
    engine: &dyn LlmEngine,
    request: &GenerationRequest,
    limits: &Limits,
    cancel: &CancellationToken,
    progress: Option<&mut dyn ChunkSink>,
) -> Result<GenerationResponse, EngineError> {
    validate_request(request, limits).map_err(EngineError::InvalidRequest)?;
    let found = engine.info().contract_version;
    if found != CONTRACT_VERSION {
        return Err(EngineError::ContractMismatch { found });
    }
    if cancel.is_cancelled() {
        return Err(EngineError::Cancelled);
    }
    let mut sink = BoundedSink {
        text: String::new(),
        tokens: 0,
        max_tokens: request.max_output_tokens,
        max_bytes: limits.max_output_bytes,
        cancel,
        violation: None,
        forward: progress,
    };
    let result = engine.generate(request, &mut sink, cancel);
    // Trusted-side violations take precedence over whatever the engine reports.
    if let Some(violation) = sink.violation {
        return Err(violation);
    }
    let finish = result?;
    if cancel.is_cancelled() {
        return Err(EngineError::Cancelled);
    }
    Ok(GenerationResponse {
        text: sink.text,
        tokens: sink.tokens,
        finish,
    })
}

/// Shared helper for scripted engines: a FIFO protected by a mutex.
#[derive(Debug)]
struct Script<T>(Mutex<VecDeque<T>>);

impl<T> Default for Script<T> {
    fn default() -> Self {
        Self(Mutex::new(VecDeque::new()))
    }
}

impl<T> Script<T> {
    fn new(items: impl IntoIterator<Item = T>) -> Self {
        Self(Mutex::new(items.into_iter().collect()))
    }

    fn pop(&self) -> Option<T> {
        // A poisoned lock only means another test thread panicked; the queue
        // itself is still consistent, so recover it.
        let mut queue = match self.0.lock() {
            Ok(guard) => guard,
            Err(poisoned) => poisoned.into_inner(),
        };
        queue.pop_front()
    }
}

#[cfg(test)]
mod tests;
