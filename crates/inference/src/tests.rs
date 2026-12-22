use super::*;

fn request(max_output_tokens: u32) -> GenerationRequest {
    GenerationRequest {
        prompt_template_id: "appspec-v0/test".to_owned(),
        instructions: "Emit an AppSpec.".to_owned(),
        data: "Synthetic intent: expense tracker.".to_owned(),
        max_output_tokens,
    }
}

fn chunks(items: &[&str]) -> Vec<String> {
    items.iter().map(|s| (*s).to_owned()).collect()
}

struct Collect(Vec<String>);

impl ChunkSink for Collect {
    fn on_chunk(&mut self, chunk: &str) -> ChunkControl {
        self.0.push(chunk.to_owned());
        ChunkControl::Continue
    }
}

struct StopAfter(usize);

impl ChunkSink for StopAfter {
    fn on_chunk(&mut self, _chunk: &str) -> ChunkControl {
        if self.0 == 0 {
            return ChunkControl::Stop;
        }
        self.0 -= 1;
        ChunkControl::Continue
    }
}

fn run(engine: &FakeEngine, req: &GenerationRequest) -> Result<GenerationResponse, EngineError> {
    generate_bounded(
        engine,
        req,
        &Limits::default(),
        &CancellationToken::new(),
        None,
    )
}

#[test]
fn streams_chunks_and_returns_full_text() {
    let engine = FakeEngine::new([FakeOutcome::Chunks(chunks(&["{\"a\":", "1}"]))]);
    let mut progress = Collect(Vec::new());
    let result = generate_bounded(
        &engine,
        &request(16),
        &Limits::default(),
        &CancellationToken::new(),
        Some(&mut progress),
    );
    assert_eq!(
        result,
        Ok(GenerationResponse {
            text: "{\"a\":1}".to_owned(),
            tokens: 2,
            finish: FinishReason::EndOfOutput,
        })
    );
    assert_eq!(progress.0, chunks(&["{\"a\":", "1}"]));
}

#[test]
fn identical_scripts_are_deterministic() {
    let script = || FakeEngine::new([FakeOutcome::Chunks(chunks(&["x", "y", "z"]))]);
    assert_eq!(run(&script(), &request(8)), run(&script(), &request(8)));
}

#[test]
fn records_requests_with_instructions_and_data_separate() {
    let engine = FakeEngine::single("{}");
    let req = request(4);
    assert!(run(&engine, &req).is_ok());
    let seen = engine.requests();
    assert_eq!(seen, vec![req]);
    assert!(!seen[0].instructions.contains("Synthetic intent"));
}

#[test]
fn exhausted_script_is_unavailable() {
    let engine = FakeEngine::new([]);
    assert_eq!(run(&engine, &request(4)), Err(EngineError::Unavailable));
}

#[test]
fn engine_errors_propagate() {
    let engine = FakeEngine::new([FakeOutcome::Fail(EngineError::Internal { code: 7 })]);
    assert_eq!(
        run(&engine, &request(4)),
        Err(EngineError::Internal { code: 7 })
    );
}

#[test]
fn cancelled_before_start_does_not_call_engine() {
    let engine = FakeEngine::single("{}");
    let cancel = CancellationToken::new();
    cancel.cancel();
    let result = generate_bounded(&engine, &request(4), &Limits::default(), &cancel, None);
    assert_eq!(result, Err(EngineError::Cancelled));
    assert!(engine.requests().is_empty());
}

#[test]
fn cancellation_mid_stream_discards_partial_output() {
    let engine = FakeEngine::new([FakeOutcome::CancelAfter {
        chunks: chunks(&["a", "b", "c", "d"]),
        before: 2,
    }]);
    let cancel = CancellationToken::new();
    let result = generate_bounded(&engine, &request(16), &Limits::default(), &cancel, None);
    assert_eq!(result, Err(EngineError::Cancelled));
    assert!(cancel.is_cancelled());
}

#[test]
fn cancellation_token_is_shared_across_clones_and_threads() {
    let token = CancellationToken::new();
    let clone = token.clone();
    let handle = std::thread::spawn(move || clone.cancel());
    assert!(handle.join().is_ok());
    assert!(token.is_cancelled());
}

#[test]
fn progress_sink_stop_cancels_generation() {
    let engine = FakeEngine::new([FakeOutcome::Chunks(chunks(&["a", "b", "c"]))]);
    let mut stop = StopAfter(1);
    let result = generate_bounded(
        &engine,
        &request(16),
        &Limits::default(),
        &CancellationToken::new(),
        Some(&mut stop),
    );
    assert_eq!(result, Err(EngineError::Cancelled));
}

#[test]
fn well_behaved_engine_reports_token_budget_reached() {
    let engine = FakeEngine::new([FakeOutcome::Chunks(chunks(&["a", "b", "c", "d"]))]);
    let result = run(&engine, &request(2));
    assert_eq!(
        result,
        Ok(GenerationResponse {
            text: "ab".to_owned(),
            tokens: 2,
            finish: FinishReason::TokenBudgetReached,
        })
    );
}

#[test]
fn runaway_engine_cannot_exceed_token_budget() {
    let engine = FakeEngine::new([FakeOutcome::Runaway(chunks(&["a", "b", "c", "d"]))]);
    assert_eq!(
        run(&engine, &request(2)),
        Err(EngineError::TokenBudgetExceeded)
    );
}

#[test]
fn runaway_engine_cannot_exceed_output_bytes() {
    let limits = Limits {
        max_output_bytes: 5,
        ..Limits::default()
    };
    let engine = FakeEngine::new([FakeOutcome::Runaway(chunks(&["abc", "def", "ghi"]))]);
    let result = generate_bounded(
        &engine,
        &request(16),
        &limits,
        &CancellationToken::new(),
        None,
    );
    assert_eq!(result, Err(EngineError::OutputLimitExceeded));
}

#[test]
fn output_exactly_at_byte_limit_is_accepted() {
    let limits = Limits {
        max_output_bytes: 6,
        ..Limits::default()
    };
    let engine = FakeEngine::new([FakeOutcome::Chunks(chunks(&["abc", "def"]))]);
    let result = generate_bounded(
        &engine,
        &request(16),
        &limits,
        &CancellationToken::new(),
        None,
    );
    assert_eq!(result.map(|r| r.text), Ok("abcdef".to_owned()));
}

#[test]
fn rejects_missing_template_id_without_calling_engine() {
    let engine = FakeEngine::single("{}");
    let mut req = request(4);
    req.prompt_template_id.clear();
    assert_eq!(
        run(&engine, &req),
        Err(EngineError::InvalidRequest(
            InvalidRequest::MissingTemplateId
        ))
    );
    assert!(engine.requests().is_empty());
}

#[test]
fn rejects_empty_instructions() {
    let mut req = request(4);
    req.instructions.clear();
    assert_eq!(
        validate_request(&req, &Limits::default()),
        Err(InvalidRequest::EmptyInstructions)
    );
}

#[test]
fn rejects_oversized_prompt() {
    let limits = Limits {
        max_prompt_bytes: 10,
        ..Limits::default()
    };
    assert_eq!(
        validate_request(&request(4), &limits),
        Err(InvalidRequest::PromptTooLarge)
    );
}

#[test]
fn rejects_zero_and_excessive_token_budgets() {
    let limits = Limits::default();
    assert_eq!(
        validate_request(&request(0), &limits),
        Err(InvalidRequest::OutputTokensOutOfRange)
    );
    assert_eq!(
        validate_request(&request(limits.max_output_tokens + 1), &limits),
        Err(InvalidRequest::OutputTokensOutOfRange)
    );
    assert_eq!(
        validate_request(&request(limits.max_output_tokens), &limits),
        Ok(())
    );
}

#[test]
fn errors_do_not_echo_prompt_or_output() {
    let messages = [
        EngineError::InvalidRequest(InvalidRequest::PromptTooLarge),
        EngineError::Cancelled,
        EngineError::OutputLimitExceeded,
        EngineError::TokenBudgetExceeded,
        EngineError::Unavailable,
        EngineError::Internal { code: 3 },
    ]
    .map(|e| e.to_string());
    for message in messages {
        assert!(!message.contains("Synthetic intent"), "{message}");
        assert!(!message.is_empty());
    }
}

#[test]
fn engine_is_usable_as_shared_trait_object() {
    fn assert_send_sync<T: Send + Sync + ?Sized>() {}
    assert_send_sync::<dyn LlmEngine>();
    let engine: Arc<dyn LlmEngine> = Arc::new(FakeEngine::single("{}"));
    assert_eq!(engine.info().contract_version, CONTRACT_VERSION);
}
