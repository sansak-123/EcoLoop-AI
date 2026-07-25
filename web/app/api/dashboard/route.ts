import { NextResponse } from "next/server";
import { getDashboardData } from "../../lib/data";

export const dynamic = "force-dynamic";
export function GET() {
  try { return NextResponse.json(getDashboardData()); }
  catch { return NextResponse.json({ error: "Run the EcoLoop simulation first: python -m ecoloop.run --days 7" }, { status: 503 }); }
}
