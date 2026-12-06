// TripConditions — the Conditions tab's destination card (`hn travel trip-conditions --json`): one
// panel per trip in the next 60 days. Inside the 16-day forecast it shows, per place, a row a day (sky,
// high/low, rain, gusts, daylight) and the air quality; before that, the date the forecast opens and
// whether the month is one of the place's listed best months. A trip still being decided shows every
// candidate place. The trip's title opens the trip.

import type { PlaceConditions, TripConditionsReport } from "./generated/contracts";
import { useNav } from "./nav";

export function whenText(startsIn: number): string {
  if (startsIn < 0) return "under way";
  if (startsIn === 0) return "today";
  return startsIn === 1 ? "tomorrow" : `in ${startsIn} days`;
}

export function seasonText(p: PlaceConditions): string | null {
  if (p.in_season == null) return null;
  return p.in_season ? "a listed best month" : "not a listed best month";
}

function airFor(p: PlaceConditions, date: string): string {
  const a = p.air.find((x) => x.date === date);
  return a && a.us_aqi_max != null ? `AQI ${a.us_aqi_max}` : "";
}

export default function TripConditions({ data }: { data: TripConditionsReport }) {
  const nav = useNav();
  const trips = data?.trips ?? [];
  if (!trips.length) return <p className="projections-empty">No trip in the next 60 days.</p>;
  return (
    <div className="tripcond">
      {trips.map((t) => (
        <section key={t.slug} className="tripcond-trip">
          <header className="tripcond-head">
            <a href="#" onClick={(e) => { e.preventDefault(); nav.navigate({ zone: "dash", follows: t.kind, pick: t.slug }); }}>
              {t.title} ↗
            </a>
            <span>{t.start}{t.end !== t.start ? ` → ${t.end}` : ""} · {whenText(t.starts_in)}</span>
            {t.forecast_from && <em>forecast opens {t.forecast_from}</em>}
          </header>
          {t.note && <p className="projections-empty">{t.note}</p>}
          <div className="tripcond-places">
            {t.places.map((p) => (
              <div key={p.name} className="tripcond-place">
                <strong title={p.location || undefined}>{p.name}</strong>
                {seasonText(p) && <span className={`tripcond-season${p.in_season ? " in" : ""}`}>{seasonText(p)}</span>}
                {p.rows.length > 0 && (
                  <table className="tripcond-days">
                    <tbody>
                      {p.rows.map((r) => (
                        <tr key={r.date}>
                          <td>{r.day} {r.date.slice(5)}</td>
                          <td>{r.sky}</td>
                          <td className="num">{r.high} / {r.low}</td>
                          <td>{r.rain}</td>
                          <td>{r.gusts}</td>
                          <td>{r.daylight}</td>
                          <td>{airFor(p, r.date)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {p.note && <span className="tripcond-note">{p.note}</span>}
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
