import React, { useState } from "react";
import { api } from "../api";

export default function Io() {
  // 默认口径对准本次夹具：坏块页标物4（逻4）后，到读写页给逻4写一笔「标坏甲」
  const [lba, setLba] = useState(4);
  const [payload, setPayload] = useState("标坏甲");
  const [last, setLast] = useState(null);
  const [err, setErr] = useState("");

  const run = async (path, body) => {
    setErr("");
    try {
      const row = await api(path, { method: "POST", body: JSON.stringify(body) });
      setLast(row);
    } catch (e) {
      setErr(e.message);
    }
  };

  return (
    <section className="sheet" data-testid="io-page">
      <h2>读写</h2>
      <div className="form-line">
        <input
          data-testid="io-lba"
          type="number"
          min="0"
          value={lba}
          onChange={(e) => setLba(e.target.value)}
          aria-label="逻辑号"
        />
        <input
          data-testid="io-payload"
          value={payload}
          onChange={(e) => setPayload(e.target.value)}
          aria-label="写入字节"
        />
        <button data-testid="io-write" onClick={() => run("/读写/写入", { lba: Number(lba), payload })}>
          写入
        </button>
        <button className="ghost" onClick={() => run("/读写/半截", { lba: Number(lba), payload })}>写到一半</button>
        <button className="ghost" onClick={() => run("/读写/读出", { lba: Number(lba) })}>读出</button>
        <button className="ghost" onClick={() => run("/读写/读出", { lba: Number(lba), soft: true })}>软错读</button>
        <button className="ghost" data-testid="io-verify" onClick={() => run("/读写/读回", { lba: Number(lba) })}>读回校验</button>
      </div>
      {err && <p className="err" data-testid="io-error">{err}</p>}
      {last && (
        <p className="io-receipt" data-testid="io-result">
          逻{last.lba} → 物{last.phys_no} · 第{last.generation}代 · {last.kind} · {last.align}
          <span className="tag">{last.payload || "空"}</span>
          {last.verify && <span className="tag">{last.verify}</span>}
          {last.result && <span className="tag">{last.result}</span>}
        </p>
      )}
    </section>
  );
}
