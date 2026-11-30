import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  AuditEvent,
  Coverage,
  CoverageLine,
  Exposure,
  FieldProblem,
  Hedge,
  setActor,
} from "./api";

type Tab = "couverture" | "expositions" | "contrats" | "journal";

const STATUS_LABEL: Record<string, string> = {
  conforme: "Conforme",
  sous_couvert: "Sous-couvert",
  sur_couvert: "Sur-couvert",
  sens_inverse: "Sens inverse",
  sans_exposition: "Couverture sans exposition",
  sans_politique: "Hors politique",
  vide: "Vide",
};

const today = () => new Date().toISOString().slice(0, 10);

const amount = (text: string | null) =>
  text === null ? "—" : Number(text).toLocaleString("fr-CA", { maximumFractionDigits: 2 });

const percent = (text: string | null) =>
  text === null ? "—" : `${(Number(text) * 100).toLocaleString("fr-CA", { maximumFractionDigits: 1 })} %`;

function describe(error: unknown): { message: string; problems: FieldProblem[] } {
  if (error instanceof ApiError) return { message: error.message, problems: error.problems() };
  return { message: "Le serveur ne répond pas.", problems: [] };
}

export function App() {
  const [tab, setTab] = useState<Tab>("couverture");
  const [actorName, setActorName] = useState("analyste");
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => setActor(actorName), [actorName]);

  return (
    <div className="page">
      <header>
        <h1>Couverture de change</h1>
        <label className="actor">
          Opérateur
          <input value={actorName} onChange={(e) => setActorName(e.target.value)} maxLength={80} />
        </label>
      </header>
      <nav>
        {(["couverture", "expositions", "contrats", "journal"] as Tab[]).map((name) => (
          <button key={name} className={tab === name ? "current" : ""} onClick={() => setTab(name)}>
            {name[0].toUpperCase() + name.slice(1)}
          </button>
        ))}
      </nav>
      <main>
        {tab === "couverture" && <CoverageView version={version} onChange={refresh} />}
        {tab === "expositions" && <ExposuresView version={version} onChange={refresh} />}
        {tab === "contrats" && <HedgesView version={version} onChange={refresh} />}
        {tab === "journal" && <AuditView version={version} />}
      </main>
    </div>
  );
}

function Problems({ message, problems }: { message: string; problems: FieldProblem[] }) {
  return (
    <div className="notice error" role="alert">
      <strong>{message}</strong>
      {problems.length > 0 && (
        <ul>
          {problems.map((p, i) => (
            <li key={i}>
              {p.line ? `Ligne ${p.line}, ` : ""}
              {p.field} : {p.message}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RatioBar({ line }: { line: CoverageLine }) {
  if (line.ratio === null) return <span className="muted">—</span>;
  const scale = 1.5;
  const clamp = (v: number) => Math.max(0, Math.min(v / scale, 1)) * 100;
  const ratio = Number(line.ratio);
  return (
    <div className="bar" title={`Ratio ${percent(line.ratio)}`}>
      {line.min_ratio !== null && line.max_ratio !== null && (
        <div
          className="band"
          style={{
            left: `${clamp(Number(line.min_ratio))}%`,
            width: `${clamp(Number(line.max_ratio)) - clamp(Number(line.min_ratio))}%`,
          }}
        />
      )}
      <div className={`fill ${line.status}`} style={{ width: `${clamp(ratio)}%` }} />
    </div>
  );
}

function CoverageView({ version, onChange }: { version: number; onChange: () => void }) {
  const [asOf, setAsOf] = useState(today());
  const [data, setData] = useState<Coverage | null>(null);
  const [failure, setFailure] = useState<ReturnType<typeof describe> | null>(null);
  const [info, setInfo] = useState("");

  useEffect(() => {
    api.coverage(asOf).then(setData, (e) => setFailure(describe(e)));
  }, [asOf, version]);

  const loadRates = async (source: "bce" | "exemple") => {
    setFailure(null);
    try {
      const result = await api.refreshRates(source);
      setInfo(`${result.count} taux chargés, datés du ${result.as_of}.`);
      onChange();
    } catch (e) {
      setFailure(describe(e));
    }
  };

  return (
    <section>
      <div className="toolbar">
        <label>
          Date d'analyse
          <input type="date" value={asOf} onChange={(e) => e.target.value && setAsOf(e.target.value)} />
        </label>
        <span className="spacer" />
        <button onClick={() => loadRates("bce")}>Charger les taux de la BCE</button>
        <button onClick={() => loadRates("exemple")}>Taux d'exemple</button>
      </div>
      {failure && <Problems {...failure} />}
      {info && <div className="notice">{info}</div>}
      {data && (
        <>
          <p className="muted">
            {data.alerts.length === 0
              ? "Aucune tranche hors politique."
              : `${data.alerts.length} tranche(s) hors politique.`}{" "}
            {data.rates_as_of
              ? `Montants ouverts valorisés en ${data.base_currency} aux taux du ${data.rates_as_of}.`
              : "Aucun taux chargé : les montants ouverts ne sont pas valorisés."}
            {data.matured_excluded > 0 && ` ${data.matured_excluded} élément(s) échu(s) exclu(s).`}
          </p>
          {data.lines.length === 0 ? (
            <p>Aucune exposition à venir. Importez un fichier dans l'onglet Expositions.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Devise</th>
                  <th>Échéance</th>
                  <th className="num">Exposition</th>
                  <th className="num">Couvert</th>
                  <th className="num">Ratio</th>
                  <th>Cible</th>
                  <th className="wide">Position</th>
                  <th className="num">Ouvert ({data.base_currency})</th>
                  <th>État</th>
                </tr>
              </thead>
              <tbody>
                {data.lines.map((line) => (
                  <tr key={line.currency + line.bucket}>
                    <td>{line.currency}</td>
                    <td>{line.bucket}</td>
                    <td className="num">{amount(line.exposure)}</td>
                    <td className="num">{amount(line.hedged)}</td>
                    <td className="num">{percent(line.ratio)}</td>
                    <td>
                      {line.min_ratio === null
                        ? "—"
                        : `${percent(line.min_ratio)} à ${percent(line.max_ratio)}`}
                    </td>
                    <td className="wide">
                      <RatioBar line={line} />
                    </td>
                    <td className="num">{amount(line.open_in_base)}</td>
                    <td>
                      <span className={`status ${line.status}`}>
                        {STATUS_LABEL[line.status] ?? line.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}

function ExposuresView({ version, onChange }: { version: number; onChange: () => void }) {
  const [rows, setRows] = useState<Exposure[]>([]);
  const [failure, setFailure] = useState<ReturnType<typeof describe> | null>(null);
  const [info, setInfo] = useState("");

  useEffect(() => {
    api.exposures().then(setRows, (e) => setFailure(describe(e)));
  }, [version]);

  const upload = async (file: File | undefined) => {
    if (!file) return;
    setFailure(null);
    setInfo("");
    try {
      const result = await api.importExposures(file);
      setInfo(`${result.rows_imported} ligne(s) importée(s) depuis ${file.name}.`);
      onChange();
    } catch (e) {
      setFailure(describe(e));
    }
  };

  return (
    <section>
      <div className="toolbar">
        <label className="file">
          Importer un fichier CSV
          <input
            type="file"
            accept=".csv,text/csv"
            onChange={(e) => {
              upload(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </label>
        <span className="muted">
          Colonnes : reference, entity, currency, amount, value_date. Montant positif pour une
          créance, négatif pour une dette.
        </span>
      </div>
      {failure && <Problems {...failure} />}
      {info && <div className="notice">{info}</div>}
      <table>
        <thead>
          <tr>
            <th>Référence</th>
            <th>Entité</th>
            <th>Devise</th>
            <th className="num">Montant</th>
            <th>Échéance</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>{row.reference}</td>
              <td>{row.entity}</td>
              <td>{row.currency}</td>
              <td className="num">{amount(row.amount)}</td>
              <td>{row.value_date}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="muted">Aucune exposition.</p>}
    </section>
  );
}

const EMPTY_HEDGE = { currency: "USD", notional: "", forward_rate: "", maturity_date: "", counterparty: "" };

function HedgesView({ version, onChange }: { version: number; onChange: () => void }) {
  const [rows, setRows] = useState<Hedge[]>([]);
  const [form, setForm] = useState(EMPTY_HEDGE);
  const [failure, setFailure] = useState<ReturnType<typeof describe> | null>(null);

  useEffect(() => {
    api.hedges().then(setRows, (e) => setFailure(describe(e)));
  }, [version]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setFailure(null);
    try {
      await api.bookHedge(form);
      setForm(EMPTY_HEDGE);
      onChange();
    } catch (e) {
      setFailure(describe(e));
    }
  };

  const cancel = async (hedge: Hedge) => {
    const reason = window.prompt(`Motif d'annulation du contrat ${hedge.currency} ${hedge.notional} ?`);
    if (reason === null) return;
    setFailure(null);
    try {
      await api.cancelHedge(hedge.id, reason);
      onChange();
    } catch (e) {
      setFailure(describe(e));
    }
  };

  const field = (name: keyof typeof EMPTY_HEDGE) => ({
    value: form[name],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [name]: e.target.value }),
  });

  return (
    <section>
      <form className="toolbar" onSubmit={submit}>
        <label>
          Devise
          <input {...field("currency")} maxLength={3} size={4} required />
        </label>
        <label>
          Notionnel
          <input {...field("notional")} inputMode="decimal" placeholder="vendu +, acheté −" required />
        </label>
        <label>
          Taux à terme
          <input {...field("forward_rate")} inputMode="decimal" size={8} required />
        </label>
        <label>
          Échéance
          <input type="date" {...field("maturity_date")} required />
        </label>
        <label>
          Contrepartie
          <input {...field("counterparty")} required />
        </label>
        <button type="submit">Enregistrer le contrat</button>
      </form>
      {failure && <Problems {...failure} />}
      <table>
        <thead>
          <tr>
            <th>Devise</th>
            <th className="num">Notionnel</th>
            <th className="num">Taux à terme</th>
            <th>Échéance</th>
            <th>Contrepartie</th>
            <th>État</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className={row.status === "cancelled" ? "cancelled" : ""}>
              <td>{row.currency}</td>
              <td className="num">{amount(row.notional)}</td>
              <td className="num">{row.forward_rate}</td>
              <td>{row.maturity_date}</td>
              <td>{row.counterparty}</td>
              <td>{row.status === "active" ? "Actif" : "Annulé"}</td>
              <td>{row.status === "active" && <button onClick={() => cancel(row)}>Annuler</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="muted">Aucun contrat.</p>}
    </section>
  );
}

function AuditView({ version }: { version: number }) {
  const [rows, setRows] = useState<AuditEvent[]>([]);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    api.audit().then(setRows, () => setRows([]));
  }, [version]);

  const verify = async () => {
    const r = await api.verify();
    setResult({
      ok: r.ok,
      text: r.ok
        ? `Chaîne intacte sur ${r.count} événement(s).`
        : `Chaîne rompue à l'événement ${r.first_bad_seq} : ${r.reason}.`,
    });
  };

  const replay = async () => {
    const r = await api.replay();
    setResult({
      ok: r.ok,
      text: r.ok
        ? `Rejeu de ${r.events_replayed} événement(s) : l'état obtenu est identique à l'état en service.`
        : "Écart : l'état en service ne correspond pas au rejeu du journal.",
    });
  };

  return (
    <section>
      <div className="toolbar">
        <button onClick={verify}>Vérifier la chaîne</button>
        <button onClick={replay}>Rejouer le journal</button>
      </div>
      {result && <div className={`notice ${result.ok ? "" : "error"}`}>{result.text}</div>}
      <table>
        <thead>
          <tr>
            <th className="num">N°</th>
            <th>Enregistré (UTC)</th>
            <th>Opérateur</th>
            <th>Événement</th>
            <th>Hachage</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.seq}>
              <td className="num">{row.seq}</td>
              <td>{row.recorded_at.slice(0, 19).replace("T", " ")}</td>
              <td>{row.actor}</td>
              <td>{row.summary}</td>
              <td className="hash" title={row.hash}>
                {row.hash.slice(0, 12)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="muted">Le journal est vide.</p>}
    </section>
  );
}
