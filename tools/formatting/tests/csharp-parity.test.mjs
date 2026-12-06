import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { format } from "../format.mjs";

const fixtures = JSON.parse(await readFile(new URL("csharp-baseline.json", import.meta.url), "utf8"));
for (const { name, input, output, error } of fixtures) {
    test(`C# baseline: ${name}`, async () => {
        if (error) {
            await assert.rejects(format(input, "baseline.cs"), (err) => err.message.trim() === error);
        } else {
            assert.equal(await format(input, "baseline.cs"), output);
            assert.equal(await format(output, "baseline.cs"), output);
        }
    });
}
