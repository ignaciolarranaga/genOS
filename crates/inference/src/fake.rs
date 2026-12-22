//! Deterministic fake engine for tests. Never use it in production builds.

use std::sync::Mutex;

use crate::{
    CONTRACT_VERSION, CancellationToken, ChunkControl, ChunkSink, EngineError, EngineInfo,
    FinishReason, GenerationRequest, LlmEngine, Script,
};

/// One scripted result for a single `generate` call.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FakeOutcome {
    /// Stream these chunks (one token each) in order, then finish with
    /// `EndOfOutput`. Behaves like a correct engine: it stops before the token
    /// budget would be exceeded and reports `TokenBudgetReached`.
    Chunks(Vec<String>),
    /// Like [`FakeOutcome::Chunks`], but each chunk declares its own token
    /// count (grouped tokens). Still well-behaved with respect to the budget.
    Grouped(Vec<(String, u32)>),
    /// Stream these `(chunk, declared tokens)` pairs, ignoring
    /// `ChunkControl::Stop`, the token budget and cancellation. Simulates a
    /// misbehaving adapter, to prove trusted bounds still hold.
    Runaway(Vec<(String, u32)>),
    /// Stream `before` chunks, then cancel the token (simulating a user tap
    /// mid-generation), then keep streaming the rest.
    CancelAfter {
        /// Chunks to stream in total (one token each).
        chunks: Vec<String>,
        /// Number of chunks delivered before cancellation fires.
        before: usize,
    },
    /// Fail immediately with this error.
    Fail(EngineError),
}

/// Deterministic, scripted [`LlmEngine`].
///
/// Each `generate` call consumes the next [`FakeOutcome`]. When the script is
/// exhausted, calls fail with [`EngineError::Unavailable`]. Requests are
/// recorded so tests can assert on prompt construction (for example that
/// imported text is only in `data`).
#[derive(Debug)]
pub struct FakeEngine {
    script: Script<FakeOutcome>,
    seen: Mutex<Vec<GenerationRequest>>,
    contract_version: u32,
}

impl Default for FakeEngine {
    fn default() -> Self {
        Self::new([])
    }
}

impl FakeEngine {
    /// Creates a fake that replays `outcomes` in order.
    #[must_use]
    pub fn new(outcomes: impl IntoIterator<Item = FakeOutcome>) -> Self {
        Self {
            script: Script::new(outcomes),
            seen: Mutex::new(Vec::new()),
            contract_version: CONTRACT_VERSION,
        }
    }

    /// Convenience: a fake that returns `text` as a single chunk, once.
    #[must_use]
    pub fn single(text: &str) -> Self {
        Self::new([FakeOutcome::Chunks(vec![text.to_owned()])])
    }

    /// Makes the fake report a different contract version (for negative tests).
    #[must_use]
    pub fn with_contract_version(mut self, version: u32) -> Self {
        self.contract_version = version;
        self
    }

    /// Requests received so far, in order.
    #[must_use]
    pub fn requests(&self) -> Vec<GenerationRequest> {
        match self.seen.lock() {
            Ok(guard) => guard.clone(),
            Err(poisoned) => poisoned.into_inner().clone(),
        }
    }

    fn record(&self, request: &GenerationRequest) {
        let mut seen = match self.seen.lock() {
            Ok(guard) => guard,
            Err(poisoned) => poisoned.into_inner(),
        };
        seen.push(request.clone());
    }
}

impl LlmEngine for FakeEngine {
    fn info(&self) -> EngineInfo {
        EngineInfo {
            contract_version: self.contract_version,
            engine: "fake".to_owned(),
            model_id: "fake:deterministic".to_owned(),
            streaming: true,
        }
    }

    fn generate(
        &self,
        request: &GenerationRequest,
        sink: &mut dyn ChunkSink,
        cancel: &CancellationToken,
    ) -> Result<FinishReason, EngineError> {
        self.record(request);
        let Some(outcome) = self.script.pop() else {
            return Err(EngineError::Unavailable);
        };
        let budget = request.max_output_tokens;
        match outcome {
            FakeOutcome::Fail(error) => Err(error),
            FakeOutcome::Runaway(chunks) => {
                for (chunk, tokens) in &chunks {
                    let _ignored = sink.on_chunk(chunk, *tokens);
                }
                Ok(FinishReason::EndOfOutput)
            }
            FakeOutcome::Chunks(chunks) => {
                let grouped: Vec<(String, u32)> = chunks.into_iter().map(|c| (c, 1)).collect();
                stream(&grouped, budget, sink, cancel, None)
            }
            FakeOutcome::Grouped(chunks) => stream(&chunks, budget, sink, cancel, None),
            FakeOutcome::CancelAfter { chunks, before } => {
                let grouped: Vec<(String, u32)> = chunks.into_iter().map(|c| (c, 1)).collect();
                stream(&grouped, budget, sink, cancel, Some(before))
            }
        }
    }
}

fn stream(
    chunks: &[(String, u32)],
    budget: u32,
    sink: &mut dyn ChunkSink,
    cancel: &CancellationToken,
    cancel_after: Option<usize>,
) -> Result<FinishReason, EngineError> {
    let mut used: u32 = 0;
    for (index, (chunk, tokens)) in chunks.iter().enumerate() {
        if cancel_after == Some(index) {
            cancel.cancel();
        }
        if cancel.is_cancelled() {
            return Err(EngineError::Cancelled);
        }
        let Some(next) = used.checked_add(*tokens).filter(|total| *total <= budget) else {
            return Ok(FinishReason::TokenBudgetReached);
        };
        if sink.on_chunk(chunk, *tokens) == ChunkControl::Stop {
            return Err(EngineError::Cancelled);
        }
        used = next;
    }
    Ok(FinishReason::EndOfOutput)
}
