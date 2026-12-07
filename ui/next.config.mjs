/** Static export: `mensura serve` serves ui/out. Detail pages use ?id= so no per-id pages are needed. */
const config = { output: "export", trailingSlash: true, images: { unoptimized: true }, reactStrictMode: true };
export default config;
