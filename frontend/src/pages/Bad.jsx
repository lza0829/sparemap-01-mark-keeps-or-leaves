import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Bad() {
  const [rows, setRows] = useState([]);
  const [phys, setPhys] = useState(4);
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => api("/坏块").then(setRows).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);

  const act = async (path, body, kind) => {
    setErr("");
    setNotice("");
    setBusy(true);
    try {
      const r = await api(path, { method: "POST", body: JSON.stringify(body) });
      if (kind === "mark") {
        const moves = r && Array.isArray(r.迁移) ? r.迁移 : [];
        if (moves.length) {
          const m = moves[0];
          setNotice(
            `物${r.phys_no} 已标坏（${r.听法 || "标坏当下"}）：逻${m.lba} 同一拍立刻离开物${m.from_phys} → 物${m.to_phys}` +
            `（第${m.generation}代·${m.align}，旧字节「${m.carried_payload || "空"}」已携到备块）。` +
            `现在刷新映射/盘面，三处必须是同一个结论：离开。`
          );
        } else {
          setNotice(`物${r.phys_no} 已标成已坏（该块当时没有映射挂接）。`);
        }
      }
      await load();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="sheet" data-testid="bad-page">
      <h2>坏块</h2>
      <div className="form-line">
        <input
          data-testid="bad-phys-input"
          type="number"
          min="0"
          value={phys}
          onChange={(e) => setPhys(e.target.value)}
          aria-label="要标记的物理块号"
        />
        <button
          data-testid="bad-mark-button"
          disabled={busy}
          onClick={() => act("/坏块/标记", { phys_no: Number(phys) }, "mark")}
        >
          标成已坏
        </button>
        <button className="ghost" onClick={() => act("/坏块/软错清零", { phys_no: Number(phys) })}>
          软错清零
        </button>
        <button className="ghost" data-testid="bad-refresh" onClick={load}>
          刷新列表
        </button>
      </div>
      {notice && <p className="notice" data-testid="bad-mark-notice">{notice}</p>}
      {err && <p className="err" data-testid="bad-error">{err}</p>}
      <table data-testid="bad-table">
        <thead><tr><th>物理号</th><th>软错</th><th>块上数据</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.phys_no} data-testid={`bad-row-${r.phys_no}`}>
              <td>{r.phys_no}</td>
              <td>{r.soft_hits}</td>
              <td>{r.payload || "空"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
