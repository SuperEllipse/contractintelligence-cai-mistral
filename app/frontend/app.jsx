const { useEffect, useMemo, useRef, useState } = React;

const STAGES = [
  ["storing", "Storing in data lake"],
  ["ocr", "Reading with Mistral OCR"],
  ["extracting", "Extracting terms with Mistral Medium"],
  ["ready", "Ready"],
];

async function api(path, options = {}) {
  const response = await fetch(`api/${path}`, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail =
      typeof payload.detail === "string"
        ? payload.detail
        : JSON.stringify(payload.detail || payload);
    const error = new Error(detail || `Request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function sanitiseMarkdown(markdown) {
  const parser = new DOMParser();
  const document = parser.parseFromString(
    window.marked.parse(markdown || ""),
    "text/html"
  );
  const allowed = new Set([
    "A", "BLOCKQUOTE", "BR", "CODE", "EM", "H1", "H2", "H3", "H4",
    "LI", "OL", "P", "PRE", "STRONG", "TABLE", "TBODY", "TD", "TH",
    "THEAD", "TR", "UL",
  ]);
  [...document.body.querySelectorAll("*")].forEach((node) => {
    if (!allowed.has(node.tagName)) {
      node.replaceWith(...node.childNodes);
      return;
    }
    [...node.attributes].forEach((attribute) => {
      if (node.tagName !== "A" || attribute.name !== "href") {
        node.removeAttribute(attribute.name);
      }
    });
    if (node.tagName === "A") {
      const href = node.getAttribute("href") || "";
      if (!/^(https?:|mailto:|#)/i.test(href)) node.removeAttribute("href");
      node.setAttribute("rel", "noopener noreferrer");
      node.setAttribute("target", "_blank");
    }
  });
  return document.body.innerHTML;
}

function Header({ health }) {
  const labels = {
    impala: "Impala",
    mistral: "Mistral",
    data_lake: "Data lake",
    agent: "Agent",
    ingestion: "Workflow",
  };
  return (
    <header className="topbar">
      <div>
        <p className="eyebrow">NORTHWIND ENERGY UPSTREAM</p>
        <h1>Contract Intelligence <span>· Cloudera × Mistral</span></h1>
      </div>
      <div className="health" aria-label="Service health">
        {Object.entries(labels).map(([key, label]) => {
          const item = health[key];
          const state = !item ? "checking" : item.ok ? "ok" : "bad";
          return (
            <div className="health-item" title={item?.detail || "Checking"} key={key}>
              <i className={`dot ${state}`} /> {label}
            </div>
          );
        })}
      </div>
    </header>
  );
}

function Steps({ job }) {
  const active = job?.stage === "saved" ? "ready" : job?.stage || "";
  const activeIndex = STAGES.findIndex(([key]) => key === active);
  return (
    <div className="steps">
      {STAGES.map(([key, label], index) => {
        const done = active === "ready" || index < activeIndex;
        const current = key === active && active !== "ready";
        const seconds = job?.timings?.[key]?.seconds;
        return (
          <div className={`step ${done ? "done" : ""} ${current ? "active" : ""}`} key={key}>
            <span className="step-number">{done ? "✓" : index + 1}</span>
            <div>
              <strong>{label}</strong>
              {seconds !== undefined && <small>{Number(seconds).toFixed(1)} s</small>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ConfidenceField({ info, edited = false, resolved = false, children }) {
  const [showEvidence, setShowEvidence] = useState(false);
  const evidenceId = React.useId();
  const score = info?.score;
  const scored = !edited && !resolved && typeof score === "number" && Number.isFinite(score);
  const level = scored && ["high", "medium", "low"].includes(info?.level)
    ? info.level : "unknown";
  const description = [
    `OCR confidence: ${scored ? (score * 100).toFixed(1) + "%" : "unavailable"}`,
    ...(!edited && !resolved ? info?.sources || [] : []).map((source) =>
      `Page ${source.page}: ${(source.words || []).map((word) => word.text.trim()).join(" ") || source.quote}`
    ),
  ].join("\n");
  return (
    <div
      className="confidence-field"
      onMouseEnter={() => ReactDOM.flushSync(() => setShowEvidence(true))}
      onMouseLeave={(event) => {
        if (!event.currentTarget.contains(document.activeElement)) setShowEvidence(false);
      }}
      onFocus={() => ReactDOM.flushSync(() => setShowEvidence(true))}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setShowEvidence(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") setShowEvidence(false);
      }}
    >
      <i
        className={`confidence-bar ${level}`}
        role="button"
        aria-label="Show OCR evidence"
        aria-describedby={showEvidence ? evidenceId : undefined}
        tabIndex={0}
        onClick={() => setShowEvidence(true)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            setShowEvidence(true);
          }
        }}
      />
      {showEvidence && ReactDOM.createPortal(
        <div id={evidenceId} className="confidence-tooltip" role="tooltip">
          {description}
        </div>,
        document.body
      )}
      <div className="confidence-value">
        {children}
        {edited ? <small className="confidence-note">Edited</small>
          : resolved ? <small className="confidence-note">Resolved</small>
          : info?.derived && <small className="confidence-note">Derived</small>}
      </div>
    </div>
  );
}

function ReviewPanel({ result, jobId, onSaved }) {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const [extraction, setExtraction] = useState(result.extraction);
  const [originalRates, setOriginalRates] = useState(result.extraction.rates);
  const [rateConfidence, setRateConfidence] = useState(result.confidence?.rates || []);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const header = extraction.header;

  function updateHeader(key, value) {
    setExtraction((current) => ({
      ...current,
      header: {
        ...current.header,
        [key]: value,
        evidence: [
          ...(current.header.evidence || []).filter((item) => item.field !== key),
          {
            field: key,
            derived: current.header.evidence?.find((item) => item.field === key)?.derived || false,
            sources: [],
          },
        ],
      },
    }));
  }

  function updateRate(index, key, value) {
    setExtraction((current) => ({
      ...current,
      rates: current.rates.map((rate, rateIndex) =>
        rateIndex === index ? {
          ...rate, [key]: value,
          evidence: [
            ...(rate.evidence || []).filter((item) => item.field !== key),
            {
              field: key,
              derived: rate.evidence?.find((item) => item.field === key)?.derived || false,
              sources: [],
            },
          ],
        } : rate
      ),
    }));
  }

  function removeRate(index) {
    setOriginalRates((current) => current.filter((_, rowIndex) => rowIndex !== index));
    setRateConfidence((current) => current.filter((_, rowIndex) => rowIndex !== index));
    setExtraction((current) => ({
      ...current,
      rates: current.rates.filter((_, rateIndex) => rateIndex !== index),
    }));
  }

  async function confirm() {
    setSaving(true);
    setError("");
    try {
      await api(`contracts/${jobId}/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(extraction),
      });
      if (!mounted.current) return;
      let job;
      do {
        if (job) await new Promise((resolve) => window.setTimeout(resolve, 2000));
        if (!mounted.current) return;
        job = await api(`contracts/jobs/${jobId}`);
        if (!mounted.current) return;
        if (job.stage === "failed") throw new Error(job.error || "Workflow publication failed");
      } while (job.stage !== "saved");
      onSaved(job.saved, jobId);
    } catch (requestError) {
      if (mounted.current) setError(requestError.message);
    } finally {
      if (mounted.current) setSaving(false);
    }
  }

  return (
    <section className="review">
      <div className="section-heading">
        <div>
          <p className="eyebrow">REVIEW EXTRACTION</p>
          <h2>{header.contract_ref}</h2>
        </div>
        <span className="pill">{result.pages} OCR pages</span>
      </div>
      {result.warnings?.length > 0 && (
        <div className="warning">
          <strong>Review warnings</strong>
          <ul>{result.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
        </div>
      )}
      <div className="confidence-legend" aria-label="OCR confidence legend">
        <span><i className="confidence-key high" /> High</span>
        <span><i className="confidence-key medium" /> Review</span>
        <span><i className="confidence-key low" /> Low</span>
        <span><i className="confidence-key unknown" /> Unknown / edited</span>
        <small>Matched OCR words only · hover or focus a bar for evidence</small>
      </div>
      <div className="field-grid">
        {Object.entries(header).filter(([key]) => key !== "evidence").map(([key, value]) => (
          <label key={key}>
            <span>{key.replaceAll("_", " ")}</span>
            <ConfidenceField
              info={result.confidence?.header?.[key]}
              resolved={key === "vendor_id" && result.confidence?.header?.[key]?.derived && !result.confidence?.header?.[key]?.sources?.length}
              edited={String(value ?? "") !== String(result.extraction.header[key] ?? "")}
            >
              <input value={value ?? ""} onChange={(event) => updateHeader(key, event.target.value)} />
            </ConfidenceField>
          </label>
        ))}
      </div>
      <div className="subheading">
        <h3>Rate schedule</h3>
        <span>{extraction.rates.length} rows</span>
      </div>
      <div className="table-wrap">
        <table className="edit-table">
          <thead>
            <tr>
              <th>Service</th><th>Description</th><th>Unit</th><th>Rate</th>
              <th>Valid from</th><th>Valid to</th><th>Clause</th><th />
            </tr>
          </thead>
          <tbody>
            {extraction.rates.map((rate, index) => (
              <tr key={`${rate.service_code}-${index}`}>
                {["service_code", "description", "unit", "agreed_rate", "valid_from", "valid_to", "clause_ref"].map((key) => (
                  <td key={key}>
                    <ConfidenceField
                      info={rateConfidence[index]?.[key]}
                      edited={String(rate[key] ?? "") !== String(originalRates[index]?.[key] ?? "")}
                    >
                      <input
                        aria-label={`${key} row ${index + 1}`}
                        value={rate[key] ?? ""}
                        onChange={(event) => updateRate(index, key, event.target.value)}
                      />
                    </ConfidenceField>
                  </td>
                ))}
                <td><button className="icon-button" onClick={() => removeRate(index)} title="Remove row">×</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="subheading"><h3>Clauses</h3><span>{extraction.clauses.length}</span></div>
      <div className="clauses">
        {extraction.clauses.map((clause, index) => (
          <details key={`${clause.clause_ref}-${index}`}>
            <summary>
              <span>{clause.clause_ref}</span>
              <small>{clause.clause_type.replaceAll("_", " ")} · page {clause.page}</small>
            </summary>
            <div className="clause-evidence">
              <ConfidenceField info={result.confidence?.clauses?.[index]?.clause_text}>
                <p>{clause.clause_text}</p>
              </ConfidenceField>
            </div>
          </details>
        ))}
      </div>
      {error && <div className="error">{error}</div>}
      <button className="primary" onClick={confirm} disabled={saving}>
        {saving ? "Saving to Iceberg…" : "Confirm and save to Iceberg"}
      </button>
    </section>
  );
}

function ContractList({ refreshKey }) {
  const [contracts, setContracts] = useState([]);
  const [error, setError] = useState("");
  useEffect(() => {
    api("contracts").then(setContracts).catch((requestError) => setError(requestError.message));
  }, [refreshKey]);
  return (
    <section className="contract-list">
      <div className="subheading"><h3>Loaded contracts</h3><span>{contracts.length}</span></div>
      {error && <p className="muted">{error}</p>}
      {!error && contracts.length === 0 && <p className="empty">No contracts loaded yet.</p>}
      {contracts.map((contract) => (
        <div className="contract-row" key={contract.contract_ref}>
          <div><strong>{contract.vendor_name}</strong><small>{contract.contract_ref}</small></div>
          <span>{contract.start_date} — {contract.end_date}</span>
        </div>
      ))}
    </section>
  );
}

function PendingReviews({ refreshKey, selectedId, disabled, onSelect }) {
  const [reviews, setReviews] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [unavailable, setUnavailable] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const generation = useRef(0);

  async function fetchPage(nextCursor, request) {
    setLoading(true);
    setError("");
    try {
      const page = await api(`contracts/pending${nextCursor ? "?cursor=" + encodeURIComponent(nextCursor) : ""}`);
      if (generation.current !== request) return;
      setReviews((current) => [...new Map(
        [...(nextCursor ? current : []), ...page.reviews].map((review) => [review.job_id, review])
      ).values()]);
      setCursor(page.next_cursor);
      setUnavailable((current) => (nextCursor ? current : 0) + page.unavailable);
    } catch (requestError) {
      if (generation.current === request) setError(requestError.message);
    } finally {
      if (generation.current === request) setLoading(false);
    }
  }

  useEffect(() => {
    const request = ++generation.current;
    fetchPage(null, request);
    return () => { generation.current += 1; };
  }, [refreshKey, reload]);

  return (
    <section className="contract-list pending-reviews">
      <div className="subheading">
        <h3>Pending reviews</h3>
        <button className="secondary" disabled={loading} onClick={() => setReload((value) => value + 1)}>Refresh</button>
      </div>
      <p className="muted">Shared project queue · waiting for validation</p>
      {loading && <p className="muted" role="status">Checking workflows…</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {unavailable > 0 && <p className="muted" role="status">{unavailable} executions could not be checked. Refresh to retry.</p>}
      {!loading && !error && unavailable === 0 && reviews.length === 0 && <p className="empty">No pending reviews on this page.</p>}
      {reviews.map((review) => (
        <div className="contract-row pending-row" key={review.job_id}>
          <div>
            <strong>{review.contract_ref}</strong>
            <small>{review.vendor_name}</small>
            {review.created_at && <small>{new Date(review.created_at).toLocaleString()}</small>}
          </div>
          <button
            className="secondary"
            disabled={disabled || review.job_id === selectedId}
            aria-label={`Review ${review.contract_ref}`}
            onClick={() => onSelect(review.job_id)}
          >{review.job_id === selectedId ? "Open" : "Review"}</button>
        </div>
      ))}
      {cursor && <button className="secondary" disabled={loading} onClick={() => fetchPage(cursor, generation.current)}>More executions</button>}
    </section>
  );
}

function UploadPanel() {
  const [dragging, setDragging] = useState(false);
  const [jobId, setJobId] = useState(() => window.localStorage.getItem("contract-ingest-job") || "");
  const activeJobId = useRef(jobId);
  const [job, setJob] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const input = useRef(null);

  function selectReview(id) {
    if (uploading || id === activeJobId.current) return;
    activeJobId.current = id;
    setSaved(null);
    setError("");
    setJob(null);
    setJobId(id);
    window.localStorage.setItem("contract-ingest-job", id);
  }

  async function upload(file) {
    if (!file || uploading) return;
    activeJobId.current = null;
    setJobId("");
    setUploading(true);
    setError("");
    setSaved(null);
    setJob(null);
    const form = new FormData();
    form.append("file", file);
    try {
      const response = await api("contracts/upload", { method: "POST", body: form });
      activeJobId.current = response.job_id;
      setJobId(response.job_id);
      window.localStorage.setItem("contract-ingest-job", response.job_id);
      setJob({ stage: "storing", timings: {} });
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setUploading(false);
    }
  }

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    let timer;
    async function poll() {
      try {
        const current = await api(`contracts/jobs/${jobId}`);
        if (cancelled || activeJobId.current !== jobId) return;
        setJob(current);
        setError("");
        if (current.stage === "saved") {
          savedContract(current.saved, jobId);
        } else if (current.stage === "ready") {
          setRefreshKey((value) => value + 1);
        } else if (!["ready", "failed"].includes(current.stage)) {
          timer = window.setTimeout(poll, 2000);
        }
      } catch (requestError) {
        if (!cancelled && activeJobId.current === jobId) {
          setError(requestError.message);
          if (![401, 403, 404].includes(requestError.status)) {
            timer = window.setTimeout(poll, 2000);
          }
        }
      }
    }
    poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [jobId]);

  function savedContract(result, completedJobId) {
    if (activeJobId.current !== completedJobId) return;
    setSaved(result);
    setRefreshKey((value) => value + 1);
  }

  return (
    <div className="panel-grid">
      <div>
        <section
          className={`dropzone ${dragging ? "dragging" : ""}`}
          onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            upload(event.dataTransfer.files[0]);
          }}
          onClick={() => input.current.click()}
        >
          <input ref={input} type="file" accept=".pdf,application/pdf" hidden onChange={(event) => upload(event.target.files[0])} />
          <div className="upload-icon">↑</div>
          <h2>{uploading ? "Uploading…" : "Drop a vendor contract here"}</h2>
          <p>PDF up to 25 MB · or click to browse</p>
        </section>
        {job && <Steps job={job} />}
        {(error || job?.stage === "failed") && (
          <div className="error"><strong>Upload failed</strong><br />{error || job.error}</div>
        )}
        {saved && (
          <div className="success">
            <strong>Saved to Iceberg</strong>
            <span>
              {saved.rows_written.contracts} contract · {saved.rows_written.contract_rate_schedule} rates · {saved.rows_written.contract_clauses} clauses
            </span>
          </div>
        )}
        {job?.stage === "ready" && !saved && (
          <ReviewPanel key={jobId} result={job.result} jobId={jobId} onSaved={savedContract} />
        )}
      </div>
      <div className="review-sidebar">
        <PendingReviews refreshKey={refreshKey} selectedId={jobId} disabled={uploading} onSelect={selectReview} />
        <ContractList refreshKey={refreshKey} />
      </div>
    </div>
  );
}

const SUGGESTIONS = [
  "How much has Meridian Drilling overbilled us against the contract rates?",
  "Which invoices are affected and why?",
  "Which contract clauses let us recover the overpayment?",
];

function Answer({ message }) {
  const html = useMemo(() => sanitiseMarkdown(message.text), [message.text]);
  return (
    <div className="message answer">
      <div className="avatar">M</div>
      <div className="bubble">
        <div className="markdown" dangerouslySetInnerHTML={{ __html: html }} />
        <small className="latency">Answered in {Number(message.seconds).toFixed(1)} s</small>
        <details className="tools">
          <summary>How the agent got this</summary>
          {message.toolCalls.length === 0 && <p>No tool calls returned.</p>}
          {message.toolCalls.map((call, index) => (
            <div className="tool-call" key={`${call.name}-${index}`}>
              <strong>{call.name}</strong>
              {call.sql ? <pre>{call.sql}</pre> : <pre>{JSON.stringify(call.arguments, null, 2)}</pre>}
            </div>
          ))}
        </details>
      </div>
    </div>
  );
}

function AskPanel() {
  const [messages, setMessages] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");

  async function ask(value) {
    const text = (value ?? question).trim();
    if (!text || asking) return;
    setMessages((current) => [...current, { role: "user", text }]);
    setQuestion("");
    setAsking(true);
    setError("");
    try {
      const submitted = await api("ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: text, conversation_id: conversationId }),
      });
      let job;
      do {
        if (job) await new Promise((resolve) => window.setTimeout(resolve, 2000));
        job = await api(`ask/jobs/${submitted.job_id}`);
        if (job.stage === "failed") throw new Error(job.error || "Agent request failed");
      } while (job.stage !== "ready");
      const response = job.result;
      setConversationId(response.conversation_id);
      setMessages((current) => [...current, {
        role: "answer",
        text: response.answer_markdown,
        toolCalls: response.tool_calls,
        seconds: job.timings.answering.seconds,
      }]);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setAsking(false);
    }
  }

  function reset() {
    setMessages([]);
    setConversationId(null);
    setQuestion("");
    setError("");
  }

  return (
    <section className="chat-card">
      <div className="section-heading">
        <div><p className="eyebrow">MISTRAL AGENT + GOVERNED ICEBERG DATA</p><h2>Ask your contract data</h2></div>
        <button className="secondary" onClick={reset}>New conversation</button>
      </div>
      {messages.length === 0 && (
        <div className="welcome">
          <h3>What would you like to investigate?</h3>
          <p>The agent queries governed invoice and contract data through the Cloudera MCP server.</p>
          <div className="suggestions">
            {SUGGESTIONS.map((suggestion) => <button key={suggestion} onClick={() => ask(suggestion)}>{suggestion}</button>)}
          </div>
        </div>
      )}
      <div className="thread">
        {messages.map((message, index) =>
          message.role === "user" ? (
            <div className="message user" key={index}><div className="bubble">{message.text}</div></div>
          ) : <Answer message={message} key={index} />
        )}
        {asking && <div className="message answer"><div className="avatar">M</div><div className="bubble thinking">Querying governed data<span>…</span></div></div>}
      </div>
      {error && <div className="error">{error}</div>}
      <form className="composer" onSubmit={(event) => { event.preventDefault(); ask(); }}>
        <textarea value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Ask about vendor invoices, rates, or contract clauses…" rows="2" />
        <button className="primary" disabled={asking || !question.trim()}>Ask</button>
      </form>
    </section>
  );
}

function App() {
  const [tab, setTab] = useState("upload");
  const [health, setHealth] = useState({});
  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const result = await api("health");
        if (active) setHealth(result);
      } catch (_) {}
    }
    refresh();
    const interval = window.setInterval(refresh, 30000);
    return () => { active = false; window.clearInterval(interval); };
  }, []);
  return (
    <>
      <Header health={health} />
      <main>
        <nav className="tabs">
          <button className={tab === "upload" ? "active" : ""} onClick={() => setTab("upload")}>Upload contract</button>
          <button className={tab === "ask" ? "active" : ""} onClick={() => setTab("ask")}>Ask your data</button>
        </nav>
        {tab === "upload" ? <UploadPanel /> : <AskPanel />}
      </main>
      <footer>Governed by Cloudera · Understood by Mistral</footer>
    </>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
