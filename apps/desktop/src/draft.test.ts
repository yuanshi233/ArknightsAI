import { expect, test } from "vitest";

import { confirmedList } from "./draft";

test("screenshot review distinguishes unknown lists from confirmed empty lists", () => {
  expect(confirmedList([], false)).toBeUndefined();
  expect(confirmedList([], true)).toMatchObject({ value: [], provenance: "observed" });
  expect(confirmedList(["example.operator"], false)).toMatchObject({
    value: ["example.operator"], provenance: "observed",
  });
});
