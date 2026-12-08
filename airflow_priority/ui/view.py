from collections.abc import Sequence

from spaday import element
from spaday.render import render_html
from spaday.ui import TextInput

from .preview import DEFAULT_RUN_TYPE, RUN_TYPES, Outcome, PreviewRow

_STYLES = """
  :root {
    color-scheme: light dark;
    font-family: system-ui, sans-serif;
    --line: light-dark(#dbe2ea, #394353);
    --surface: light-dark(#f5f7fa, #232a35);
    --muted: light-dark(#445368, #b6c1d1);
    --accent: light-dark(#154eaa, #a9c5fa);
    --warning: light-dark(#815010, #f1ba7a);
  }
  body { margin: 1.25rem auto; max-width: 68.75rem; padding: 0 1rem; }
  h1 { font-size: 1.45rem; margin: 0 0 .85rem; }
  h2 { font-size: 1.05rem; margin: 0 0 .5rem; }
  p { margin: .5rem 0; }
  .filters { display: flex; align-items: end; flex-wrap: wrap; gap: .65rem; }
  .dag-picker { flex: 0 1 20rem; position: relative; display: flex; align-items: end; gap: .25rem; }
  .dag-picker label { flex: 1; min-width: 0; }
  .dag-picker > button { flex: none; width: 2.15rem; padding: 0; }
  .dag-picker > button::after {
    content: ""; display: inline-block; width: .4rem; height: .4rem;
    border: solid currentColor; border-width: 0 .12rem .12rem 0;
    transform: translateY(-.12rem) rotate(45deg);
  }
  .suggestions {
    position: absolute; z-index: 1; inset: calc(100% + .25rem) 0 auto;
    box-sizing: border-box; margin: 0; max-height: 15rem; overflow-y: auto;
    border: 1px solid var(--line); border-radius: .35rem; padding: .2rem;
    background: Canvas; box-shadow: 0 .4rem 1rem #0002; list-style: none; font-size: .875rem;
  }
  .suggestions li { padding: .4rem .5rem; cursor: pointer; overflow-wrap: anywhere; }
  .suggestions li:hover, .suggestions [aria-selected="true"] { background: var(--surface); color: var(--accent); }
  label { display: grid; gap: .3rem; font-size: .875rem; font-weight: 600; }
  input, select, button {
    box-sizing: border-box;
    color: CanvasText;
    background: Canvas;
    border: 1px solid var(--line);
    border-radius: .35rem;
    font: inherit;
    font-size: .875rem;
    min-height: 2.15rem;
    padding: .3rem .6rem;
  }
  input { min-width: 0; width: 100%; }
  button { cursor: pointer; font-weight: 600; white-space: nowrap; }
  button:hover { background: var(--surface); }
  button.primary { color: white; background: #194f9e; border-color: #194f9e; }
  button.primary:hover { background: #143e7d; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .message { font-size: .875rem; margin: .8rem 0; }
  .warning, .filtered { color: var(--warning); }
  .results { overflow-x: auto; margin-top: 1rem; border-block: 1px solid var(--line); }
  table { border-collapse: collapse; width: 100%; font-size: .875rem; }
  thead { background: var(--surface); }
  th, td { text-align: left; border-bottom: 1px solid var(--line); padding: .38rem .65rem; }
  th { white-space: nowrap; }
  tbody tr:last-child > * { border-bottom: 0; }
  tbody td:nth-child(2) { font-variant-numeric: tabular-nums; font-weight: 600; }
  tbody td:nth-child(3) { overflow-wrap: anywhere; }
  .action { width: 1%; }
  .action, thead th:last-child { text-align: right; }
  .test { color: var(--accent); padding: .17rem .5rem; min-height: 1.7rem; }
  dialog {
    box-sizing: border-box;
    width: min(28rem, calc(100% - 2rem));
    padding: 1.15rem;
    border: 1px solid var(--line);
    border-radius: .65rem;
    color: CanvasText;
    background: Canvas;
    box-shadow: 0 .8rem 2.5rem #0003;
  }
  dialog::backdrop { background: #0c152269; }
  dialog p { font-size: .875rem; color: var(--muted); overflow-wrap: anywhere; }
  .dialog-actions { display: flex; justify-content: end; gap: .5rem; margin-top: 1rem; }
  .dialog-actions form { margin: 0; }
"""

_INTERACTIONS = """
<script>
  const picker = document.querySelector(".dag-picker");
  const field = picker.querySelector("input");
  const toggle = picker.querySelector("button");
  const list = picker.querySelector("[role=listbox]");
  const ids = Array.from(field.list.options, option => option.value);
  if (ids.length) {
    field.removeAttribute("list");
    field.setAttribute("role", "combobox");
    field.setAttribute("aria-autocomplete", "list");
    field.setAttribute("aria-controls", list.id);
    field.setAttribute("aria-expanded", "false");
    toggle.hidden = false;

    let active = -1;
    function setOpen(open) {
      list.hidden = !open;
      field.setAttribute("aria-expanded", String(open));
      toggle.setAttribute("aria-expanded", String(open));
      field.removeAttribute("aria-activedescendant");
      active = -1;
    }
    function show(query) {
      const search = query.trim().toLowerCase();
      const options = ids.filter(id => id.toLowerCase().includes(search)).map((value, index) => {
        const option = document.createElement("li");
        option.id = "priority-dag-option-" + index;
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        option.textContent = value;
        return option;
      });
      list.replaceChildren(...options);
      list.scrollTop = 0;
      setOpen(options.length > 0);
    }
    function choose(option) {
      field.value = option.textContent;
      field.focus();
      setOpen(false);
    }
    field.addEventListener("input", () => show(field.value));
    field.addEventListener("blur", event => {
      if (!picker.contains(event.relatedTarget)) setOpen(false);
    });
    toggle.addEventListener("click", () => {
      if (list.hidden) show("");
      else setOpen(false);
      field.focus();
    });
    list.addEventListener("pointerdown", event => event.preventDefault());
    list.addEventListener("click", event => {
      const option = event.target.closest("[role=option]");
      if (option) choose(option);
    });
    field.addEventListener("keydown", event => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        if (list.hidden) show(field.value);
        const count = list.children.length;
        if (list.hidden || !count) return;
        event.preventDefault();
        if (active >= 0) list.children[active].setAttribute("aria-selected", "false");
        const step = event.key === "ArrowDown" ? 1 : -1;
        active = active < 0 ? (step > 0 ? 0 : count - 1) : Math.max(0, Math.min(active + step, count - 1));
        const option = list.children[active];
        option.setAttribute("aria-selected", "true");
        field.setAttribute("aria-activedescendant", option.id);
        option.scrollIntoView({block: "nearest"});
      }
      if (!list.hidden && event.key === "Enter" && active >= 0) {
        event.preventDefault();
        choose(list.children[active]);
      }
      if (!list.hidden && event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
      }
      if (event.key === "Tab") setOpen(false);
    });
  }

  for (const button of document.querySelectorAll("button[data-review]")) {
    button.addEventListener("click", () => {
      document.getElementById(button.dataset.review).showModal();
    });
  }
</script>
"""

_BACKENDS = {
    "aws": "CloudWatch",
    "datadog": "Datadog",
    "discord": "Discord",
    "email": "Email",
    "logfire": "Logfire",
    "newrelic": "New Relic",
    "opsgenie": "Opsgenie",
    "pagerduty": "PagerDuty",
    "slack": "Slack",
    "symphony": "Symphony",
}


def render_page(
    dag_id: str = "",
    outcome: Outcome = "failed",
    rows: list[PreviewRow] | None = None,
    conflicts: list[str] | None = None,
    *,
    dag_ids: Sequence[str] = (),
    run_type: str = DEFAULT_RUN_TYPE,
    can_send: bool = False,
    csrf_token: str = "",
    message: str = "",
) -> str:
    body = element(
        "main",
        element("h1").text("Priority Alerts"),
        element(
            "form",
            element(
                "div",
                TextInput(label="DAG ID", name="dag_id", value=dag_id, placeholder="Choose or type a DAG ID", required=True)
                .prop("list", "priority-dags")
                .prop("autocomplete", "off")
                .prop("spellcheck", "false"),
                element(
                    "button",
                    type="button",
                    hidden=True,
                    tabindex="-1",
                    **{"aria-label": "Show DAGs", "aria-controls": "dag-suggestions", "aria-expanded": "false"},
                ),
                element("datalist", *(element("option", value=choice) for choice in dag_ids), id="priority-dags"),
                element(
                    "ul",
                    role="listbox",
                    id="dag-suggestions",
                    hidden=True,
                    **{"aria-label": "Tagged DAGs", "class": "suggestions"},
                ),
                **{"class": "dag-picker"},
            ),
            element(
                "select",
                element("option", value="failed", selected=outcome == "failed").text("Failure"),
                element("option", value="success", selected=outcome == "success").text("Success"),
                name="outcome",
                title="Outcome",
                **{"aria-label": "Outcome"},
            ),
            element(
                "select",
                *(element("option", value=value, selected=run_type == value).text(value.replace("_", " ").capitalize()) for value in RUN_TYPES),
                name="run_type",
                title="Run type",
                **{"aria-label": "Run type"},
            ),
            element("button", type="submit", **{"class": "primary"}).text("Preview routes"),
            method="get",
            action=".",
            **{"class": "filters"},
        ),
    )
    if message:
        body.child(element("p", role="status", **{"class": "message"}).text(message))
    for conflict in conflicts or ():
        body.child(element("p", role="status", **{"class": "message warning"}).text(conflict))
    if rows is not None:
        if rows:
            table, dialogs = _route_table(dag_id, outcome, run_type, rows, can_send, csrf_token)
            body.child(element("div", table, role="region", tabindex="0", **{"class": "results", "aria-label": "Priority routes"}))
            body.child(*dialogs)
        else:
            body.child(element("p", **{"class": "message"}).text("No applicable routes for this outcome."))

    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Priority Alerts</title><style>{_STYLES}</style>{render_html(body)}{_INTERACTIONS}</html>"
    )


def _route_table(dag_id: str, outcome: Outcome, run_type: str, rows: list[PreviewRow], can_send: bool, csrf_token: str):
    headings = ["Backend", "Priority", "Destination", "Decision", "Test alert"]
    content = element("tbody")
    dialogs = []
    for index, row in enumerate(rows):
        route = row.route
        backend = _BACKENDS.get(route.backend, route.backend)
        action = element("td", **{"class": "action"})
        if can_send and row.testable:
            dialog_id = f"test-route-{index}"
            action.child(
                element(
                    "button",
                    type="button",
                    **{
                        "class": "test",
                        "data-review": dialog_id,
                        "aria-haspopup": "dialog",
                        "aria-label": f"Test alert for {backend} P{route.priority}",
                    },
                ).text("Test alert")
            )
            dialogs.append(_test_dialog(dialog_id, dag_id, outcome, run_type, row, csrf_token))
        content.child(
            element(
                "tr",
                element("th", scope="row").text(backend),
                element("td").text(f"P{route.priority}"),
                element("td").text(row.destination),
                element("td", **{"class": "" if route.eligible else "filtered"}).text(row.decision),
                action,
            )
        )
    table = element("table", element("thead", element("tr", *(element("th", scope="col").text(label) for label in headings))), content)
    return table, dialogs


def _test_dialog(dialog_id: str, dag_id: str, outcome: Outcome, run_type: str, row: PreviewRow, csrf_token: str):
    route = row.route
    return element(
        "dialog",
        element("h2", id=f"{dialog_id}-title").text("Send test alert"),
        element("p").text(f'Send "[TEST] {dag_id}" as P{route.priority} {outcome} to {row.destination}?'),
        element(
            "div",
            element("form", element("button", type="submit", autofocus=True).text("Cancel"), method="dialog"),
            element(
                "form",
                element("input", type="hidden", name="dag_id", value=dag_id),
                element("input", type="hidden", name="outcome", value=outcome),
                element("input", type="hidden", name="run_type", value=run_type),
                element("input", type="hidden", name="backend", value=route.backend),
                element("input", type="hidden", name="priority", value=str(route.priority)),
                element("input", type="hidden", name="csrf_token", value=csrf_token),
                element("button", type="submit", **{"class": "primary"}).text("Send test alert"),
                action=".",
                method="post",
            ),
            **{"class": "dialog-actions"},
        ),
        id=dialog_id,
        **{"aria-labelledby": f"{dialog_id}-title"},
    )
