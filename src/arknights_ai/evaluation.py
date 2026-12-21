from collections import Counter
from statistics import mean, quantiles


def evaluate_history(history: dict) -> dict:
    events = history["events"]
    choices = {
        event["ref"]: event["payload"]["candidate_id"]
        for event in events
        if event["type"] == "user_choice"
    }
    reports = [event["payload"] for event in events if event["type"] == "analysis"]
    statuses = Counter(report["recommendation"]["status"] for report in reports)
    agree, comparable, attempts, usage_unknown, latencies = 0, 0, 0, 0, []
    input_tokens, output_tokens = 0, 0
    providers = Counter()
    for report in reports:
        recommendation = report["recommendation"]
        actual = choices.get(recommendation["decision_id"])
        preferred = recommendation["preferred_candidate_id"]
        if actual is not None and preferred is not None:
            comparable += 1
            agree += actual == preferred
        model_run = report["model_run"]
        if not model_run:
            continue
        providers[model_run["provider"]] += 1
        for attempt in model_run["attempts"]:
            attempts += 1
            latencies.append(attempt["elapsed_ms"])
            usage = attempt["usage"]
            if usage is None:
                usage_unknown += 1
            else:
                input_tokens += usage["input_tokens"]
                output_tokens += usage["output_tokens"]
    return {
        "run_id": history["run"]["run_id"],
        "region": history["run"]["context"]["region"],
        "decisions": len(reports),
        "statuses": statuses,
        "providers": providers,
        "observed_user_agreement": agree / comparable if comparable else None,
        "compared_decisions": comparable,
        "api_attempts": attempts,
        "attempts_without_usage": usage_unknown,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "attempt_latency_mean_ms": mean(latencies) if latencies else None,
        "attempt_latency_p95_ms": quantiles(latencies, n=20, method="inclusive")[-1]
        if len(latencies) >= 2
        else None,
        "final_outcome": next(
            (
                event["payload"]["result"]
                for event in reversed(events)
                if event["type"] == "run_ended"
            ),
            None,
        ),
    }
