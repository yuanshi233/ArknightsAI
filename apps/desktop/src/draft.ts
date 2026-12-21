export function observed(value: unknown) {
  return { value, provenance: "observed", evidence_ref: "manual.screenshot" };
}

export function confirmedList<T>(values: T[], confirmedEmpty: boolean) {
  return values.length || confirmedEmpty ? observed(values) : undefined;
}
