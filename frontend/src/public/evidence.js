export function publicEvidence(snapshot) {
  const history = snapshot.historical_performance_failures;
  return {
    passed: snapshot.counts.passed,
    planned: snapshot.counts.planned,
    trialsPassed: snapshot.counts.concurrency_trials_passed,
    trialsPlanned: snapshot.counts.concurrency_trials_planned,
    authorized: snapshot.catalog.authorized,
    unauthorized: snapshot.catalog.unauthorized,
    conditional: snapshot.catalog.conditional,
    integrity: snapshot.catalog.integrity,
    catalogTotal: snapshot.catalog.scenarios,
    catalogNote: snapshot.catalog.note,
    reportId: snapshot.source_report_id,
    history,
  };
}
