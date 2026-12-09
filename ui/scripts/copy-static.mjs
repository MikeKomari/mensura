// Copy the static export into the Python package so `mensura serve` ships with its UI (ADR 0007).
import { cpSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";

const from = fileURLToPath(new URL("../out", import.meta.url));
const to = fileURLToPath(new URL("../../src/mensura/serve/static", import.meta.url));
rmSync(to, { recursive: true, force: true });
cpSync(from, to, { recursive: true });
console.log(`copied ${from} -> ${to}`);
