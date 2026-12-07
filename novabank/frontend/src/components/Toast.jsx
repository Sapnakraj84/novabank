import React from "react";

export default function Toast({ t }) {
  return t ? <div className={"toast " + (t.ok ? "ok" : "err")} role={t.ok ? "status" : "alert"}>{t.msg}</div> : null;
}
