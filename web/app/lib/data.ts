import fs from "node:fs";
import path from "node:path";

export type Metrics = { baseline: Record<string, number | string>; agent: Record<string, number | string>; energy_reduction_pct: number; carbon_avoided_kg: number; cost_saved: number };
export type Row = { hour: number; zone: string; temperature_c: number; pmv: number; occupied: boolean; kwh: number; cooling_setpoint_c: number; carbon_g_per_kwh: number; tariff_per_kwh: number };
export type Ledger = { hour: number; zone: string; heating_c: number; cooling_c: number; reason: string; source: string };

const liveOutput = path.resolve(process.cwd(), "..", "outputs", "energyplus", "live_agent");
const latestOutput = path.resolve(process.cwd(), "..", "outputs", "latest");
const output = fs.existsSync(path.join(liveOutput, "metrics.json")) ? liveOutput : latestOutput;

function csvRows(file: string): Row[] {
  const [head, ...rows] = fs.readFileSync(path.join(output, file), "utf8").trim().split(/\r?\n/);
  const keys = head.split(",");
  return rows.map((line) => {
    const raw = Object.fromEntries(line.split(",").map((v, i) => [keys[i], v]));
    return { hour: +raw.hour, zone: raw.zone, temperature_c: +raw.temperature_c, pmv: +raw.pmv, occupied: raw.occupied === "True", kwh: +raw.kwh, cooling_setpoint_c: +raw.cooling_setpoint_c, carbon_g_per_kwh: +raw.carbon_g_per_kwh, tariff_per_kwh: +raw.tariff_per_kwh };
  });
}

export function getDashboardData() {
  const metrics = JSON.parse(fs.readFileSync(path.join(output, "metrics.json"), "utf8")) as Metrics;
  const telemetry = csvRows("telemetry.csv");
  const ledger = fs.readFileSync(path.join(output, "decision_ledger.jsonl"), "utf8").trim().split(/\r?\n/).map((line) => JSON.parse(line) as Ledger);
  return { metrics, telemetry, ledger };
}
