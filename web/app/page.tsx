import { getDashboardData } from "./lib/data";

function minMax(values: number[]): [number, number] {
  let max = -Infinity;
  let min = Infinity;
  for (const v of values) {
    if (v > max) max = v;
    if (v < min) min = v;
  }
  if (max === -Infinity) max = 0;
  if (min === Infinity) min = 0;
  return [min, max];
}

function MiniLine({ values, color = "#86efac" }: { values: number[]; color?: string }) {
  const [min, max] = minMax(values);
  const range = max - min || 1;
  const points = values
    .map((v, i) => `${(i / (values.length - 1)) * 100},${42 - ((v - min) / range) * 34}`)
    .join(" ");
  return (
    <svg viewBox="0 0 100 48" preserveAspectRatio="none" className="line">
      <polyline points={points} fill="none" stroke={color} strokeWidth="1.8" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export const dynamic = "force-dynamic";

export default function Home() {
  const { metrics, telemetry, ledger } = getDashboardData();

  const maxHour = telemetry.reduce((max, x) => (x.hour > max ? x.hour : max), 0);
  const hourly = Array.from(
    { length: maxHour + 1 },
    (_, hour) => telemetry.filter(x => x.hour === hour).reduce((sum, row) => sum + row.kwh, 0)
  );

  const latest = ledger.slice(-8).reverse();

  return (
    <main>
      <nav>
        <div className="brand"><span>◉</span> ECOLOOP <b>AI</b></div>
        <div className="status"><i /> LIVE DIGITAL TWIN</div>
      </nav>

      <section className="hero">
        <div>
          <p className="eyebrow">AUTONOMOUS BUILDING OPERATIONS</p>
          <h1>The building is<br /><em>thinking ahead.</em></h1>
          <p className="sub">Grid-aware control that cuts energy, protects comfort, and explains every decision.</p>
        </div>
        <div className="hero-card">
          <span>AGENT STATUS</span>
          <strong>Optimizing</strong>
          <p>5 zones monitored · setpoints guarded · ledger active</p>
          <div className="pulse"><i /><i /><i /><i /><i /></div>
        </div>
      </section>

      <section className="metrics">
        <article><label>ENERGY REDUCTION</label><strong>{metrics.energy_reduction_pct}%</strong><small>vs. fixed baseline</small></article>
        <article><label>CARBON AVOIDED</label><strong>{metrics.carbon_avoided_kg}<b> kg</b></strong><small>marginal-grid emissions</small></article>
        <article><label>COST SAVED</label><strong>${metrics.cost_saved}</strong><small>simulated tariff savings</small></article>
        <article><label>COMFORT EXCEPTIONS</label><strong>{metrics.agent.occupied_comfort_violation_zone_hours}</strong><small>occupied zone-hours</small></article>
      </section>

      <section className="grid">
        <article className="panel wide">
          <div className="panel-head">
            <div><label>LIVE ENERGY PROFILE</label><h2>Building load by simulated hour</h2></div>
            <span className="chip">{metrics.agent.total_kwh} kWh agent run</span>
          </div>
          <MiniLine values={hourly} />
          <div className="axis"><span>DAY 1</span><span>DAY 4</span><span>DAY 7</span></div>
        </article>

        <article className="panel">
          <label>BASELINE → AGENT</label>
          <h2>Energy comparison</h2>
          <div className="bar-row"><span>Baseline</span><div><i style={{ width: "100%" }} /></div><b>{metrics.baseline.total_kwh} kWh</b></div>
          <div className="bar-row"><span>EcoLoop</span><div><i className="green" style={{ width: `${100 - metrics.energy_reduction_pct}%` }} /></div><b>{metrics.agent.total_kwh} kWh</b></div>
          <p className="callout">↓ {metrics.energy_reduction_pct}% demand while meeting comfort boundaries.</p>
        </article>

        <article className="panel ledger">
          <div className="panel-head">
            <div><label>EXPLAINABLE DECISION LEDGER</label><h2>What the agent just did</h2></div>
            <span className="chip">AUDITABLE</span>
          </div>
          {latest.map((item, i) => (
            <div className="decision" key={`${item.hour}-${item.zone}-${i}`}>
              <span>{String(item.hour).padStart(3, "0")}h</span>
              <div><b>{item.zone}: {item.heating_c}° / {item.cooling_c}°C</b><p>{item.reason}</p></div>
            </div>
          ))}
        </article>

        <article className="panel">
          <label>CONTROL PRINCIPLES</label>
          <h2>Two-speed intelligence</h2>
          <ol>
            <li><b>Fast safety layer</b><span>Hard PMV and temperature guardrails at every timestep.</span></li>
            <li><b>Hourly supervisory agent</b><span>Reads carbon, tariff and occupancy before acting.</span></li>
            <li><b>Live EMS injection</b><span>Writes setpoints back into the EnergyPlus runtime.</span></li>
          </ol>
        </article>
      </section>
    </main>
  );
}