import { Status } from "strata-react";
import { AREA_LABEL, type EvalRecord, type EvalResult } from "../content/evals";
import { BarList, RecordTable, fmt, plain, unitOf, words } from "./charts";

function ResultBlock({ result }: { result: EvalResult }) {
  const values = result.values ? Object.entries(result.values) : [];
  const unit = unitOf(result.unit, values.map(([, v]) => v));
  return (
    <div className="space-y-1.5">
      <p className="type-label text-foreground">
        {words(result.metric)}{" "}
        <span className="type-caption font-normal text-muted-foreground">
          ({result.unit}
          {result.direction ? `; ${result.direction} is better` : ""})
        </span>
      </p>
      {values.length > 0 ? (
        <BarList items={values.map(([label, value]) => ({ label: words(label), value }))} unit={unit} />
      ) : null}
      {result.table ? <RecordTable table={result.table} /> : null}
      {result.range ? <p className="type-caption font-mono text-foreground">range {result.range}</p> : null}
      {result.derived ? <p className="type-caption text-muted-foreground">{plain(result.derived)}</p> : null}
    </div>
  );
}

/** One evaluation record: the headline always shown, the setup, every metric and the limits one click away. */
export function EvalCard({ record, open = false }: { record: EvalRecord; open?: boolean }) {
  return (
    <article id={record.id} className="rounded-surface border border-border bg-card p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-2">
        <Status tone="info">{AREA_LABEL[record.area]}</Status>
        <Status tone={record.maturity === "exploratory" ? "warning" : "success"}>{record.maturity || record.status}</Status>
        <span className="font-mono type-caption text-muted-foreground">{record.run_date}</span>
        {record.n ? <span className="font-mono type-caption text-muted-foreground">n = {record.n}</span> : null}
        <span className="font-mono type-caption text-muted-foreground">{record.id}</span>
      </div>
      <h3 className="mt-2 type-label text-foreground">{plain(record.title)}</h3>
      <p className="mt-1.5 type-body-sm text-muted-foreground">{plain(record.headline)}</p>

      <details className="group mt-3" open={open}>
        <summary className="cursor-pointer type-caption font-medium text-primary hover:underline">
          Setup, every metric and the limits
        </summary>
        <div className="mt-3 space-y-4">
          <dl className="grid gap-x-4 gap-y-1.5 type-caption sm:grid-cols-[8rem_1fr]">
            {record.dataset ? (
              <>
                <dt className="text-muted-foreground">Dataset</dt>
                <dd className="text-foreground">
                  {plain(record.dataset)}
                  {record.split ? ` · ${record.split}` : ""}
                </dd>
              </>
            ) : null}
            {record.model ? (
              <>
                <dt className="text-muted-foreground">Models</dt>
                <dd className="text-foreground">{plain(record.model)}</dd>
              </>
            ) : null}
            {record.arms.length > 0 ? (
              <>
                <dt className="text-muted-foreground">Arms</dt>
                <dd className="text-foreground">
                  <ul className="list-disc pl-4">
                    {record.arms.map((arm) => (
                      <li key={arm}>{plain(arm)}</li>
                    ))}
                  </ul>
                </dd>
              </>
            ) : null}
            {record.intervention ? (
              <>
                <dt className="text-muted-foreground">What changed</dt>
                <dd className="text-foreground">{plain(record.intervention)}</dd>
              </>
            ) : null}
          </dl>

          {record.results.map((result) => (
            <ResultBlock key={result.metric} result={result} />
          ))}

          {record.failures ? (
            <p className="type-caption text-muted-foreground">
              <strong className="text-foreground">Failures and gaps. </strong>
              {plain(record.failures)}
            </p>
          ) : null}
          {record.limitations.length > 0 ? (
            <div className="rounded-control border border-border bg-surface-sunken p-3 type-caption text-muted-foreground">
              <p className="font-medium text-foreground">Recorded limitations</p>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {record.limitations.map((l) => (
                  <li key={l}>{plain(l)}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {record.reproducibility ? (
            <p className="type-caption text-muted-foreground">
              <strong className="text-foreground">Reproduce. </strong>
              {plain(record.reproducibility)}
            </p>
          ) : null}
        </div>
      </details>
    </article>
  );
}

export { fmt };
