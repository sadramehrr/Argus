import type { NextConfig } from "next";

const config: NextConfig = {
  agentRules: false,
  devIndicators: false,
  poweredByHeader: false,
  output: process.env.MARKETHUB_STANDALONE === "1" ? "standalone" : undefined,
};

export default config;
