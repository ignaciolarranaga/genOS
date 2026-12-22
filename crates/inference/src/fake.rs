//! Deterministic fake engine for tests. Never use it in production builds.

use std::sync::Mutex;

use crate::{
    CONTRACT_VERSION, CancellationToken, ChunkControl, ChunkSink, EngineError, EngineInfo,
    FinishReason, GenerationRequest, LlmEngine, Script,
};

/// One scripted result for a single `generate` call.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FakeOutcome {
    /// Stream these chunks in order, then finish with `EndOfOutput`.
    ///
    /// If the request's token budget is smaller than the number of chunks, the
    /// fake stops at the budget and reports `TokenBudgetReached`, as a real
    /// engine would.
    Chunks(Vec<String>),
    /// Stream these chunks, ignoring `ChunkControl::Stop` and the token budget.
    /// Simulates a misbehaving adapter, to prove trusted bounds still hold.
    Runaway(Vec<String>),
    /// Stream `before` chunks, then cancel `token` (simulating a user tap
    /// mid-generation), then keep streaming the rest.
    CancelAfter {
        /// Chunks to stream in total.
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
#[derive(Debug, Default)]
pub struct FakeEngine {
    script: Script<FakeOutcome>,
    seen: Mutex<Vec<GenerationRequest>>,
}

impl FakeEngine {
    /// Creates a fake that replays `outcomes` in order.
    #[must_use]
    pub fn new(outcomes: impl IntoIterator<Item = FakeOutcome>) -> Self {
        Self {
            script: Script::new(outcomes),
            seen: Mutex::new(Vec::new()),
        }
    }

    /// Convenience: a fake that returns `text` as a single chunk, once.
    #[must_use]
    pub fn single(text: &str) -> Self {
        Self::new([FakeOutcome::Chunks(vec![text.to_owned()])])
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
            contract_version: CONTRACT_VERSION,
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
        let budget = usize::try_from(request.max_output_tokens).unwrap_or(usize::MAX);
        match outcome {
            FakeOutcome::Fail(error) => Err(error),
            FakeOutcome::Runaway(chunks) => {
                for chunk in &chunks {
                    let _ignored = sink.on_chunk(chunk);
                }
                Ok(FinishReason::EndOfOutput)
            }
            FakeOutcome::Chunks(chunks) => stream(&chunks, budget, sink, cancel, None),
            FakeOutcome::CancelAfter { chunks, before } => {
                stream(&chunks, budget, sink, cancel, Some(before))
            }
        }
    }
}

fn stream(
    chunks: &[String],
    budget: usize,
    sink: &mut dyn ChunkSink,
    cancel: &CancellationToken,
    cancel_after: Option<usize>,
) -> Result<FinishReason, EngineError> {
    for (index, chunk) in chunks.iter().enumerate() {
        if cancel_after == Some(index) {
            cancel.cancel();
        }
        if cancel.is_cancelled() {
            return Err(EngineError::Cancelled);
        }
        if index >= budget {
            return Ok(FinishReason::TokenBudgetReached);
        }
        if sink.on_chunk(chunk) == ChunkControl::Stop {
            return Err(EngineError::Cancelled);
        }
    }
    Ok(FinishReason::EndOfOutput)
}
