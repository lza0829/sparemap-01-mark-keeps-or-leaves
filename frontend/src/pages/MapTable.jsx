import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function MapTable() {
  const [rows, setRows] = useState([]);
  const [face, setFace] = useState([]);
  const [err, setErr] = useState("");

  const load = () =>
    Promise.all([api("/映射"), api("/盘面")])
      .then(([m, f]) => {
        setRows(m);
        setFace(f);
      })
      .catch((e) => setErr(e.message));

  useEffect(() => { load(); }, []);

  const kindByPhys = Object.fromEntries(face.map((c) => [c.phys_no, c.kind]));
  const hung = rows.filter((r) => kindByPhys[r.phys_no] === "已坏");

  return (
    <section className="sheet" data-testid="map-page">
      <h2>映射</h2>
      {err && <p className="err" data-testid="map-error">{err}</p>}
      {hung.length > 0 ? (
        <p className="err" data-testid="map-hung-warning">
          对拍不一致：{hung.map((r) => `逻${r.lba}仍对齐挂在已坏物${r.phys_no}`).join("；")}
        </p>
      ) : (
        <p className="notice" data-testid="map-consistent">
          对拍一致：全部逻辑号的落点都不是已坏块（听标坏当下，标坏即迁，标完不写也已离开）。
        </p>
      )}
      <table data-testid="map-table">
        <thead><tr><th>逻辑号</th><th>物理号</th><th>代次</th><th>对齐</th><th>落点块状态</th></tr></thead>
        <tbody>
          {rows.map((r) => {
            const kind = kindByPhys[r.phys_no] || "?";
            return (
              <tr
                key={r.lba}
                data-testid={`map-row-${r.lba}`}
                data-phys={r.phys_no}
                data-hung-bad={kind === "已坏" ? "1" : "0"}
                className={kind === "已坏" ? "row-hung-bad" : ""}
              >
                <td>{r.lba}</td>
                <td>{r.phys_no}</td>
                <td>{r.generation}</td>
                <td>{r.align}</td>
                <td>{kind}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
