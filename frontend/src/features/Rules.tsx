import { ArrowUp, Plus, Trash2 } from "lucide-react";
import type { Plan, Rule } from "../types";
import { Field } from "../components/ui";
import { useApp } from "../hooks/useApp";
export const rule = (model: string): Rule => ({
  model,
  params: {},
  enabled: true,
});
export function Rules({
  plan,
  change,
}: {
  plan: Plan;
  change: (p: Plan) => void;
}) {
  const {
    data: { models },
  } = useApp();
  const set = (rules: Rule[]) => change({ ...plan, rules });
  return (
    <div className="stack">
      {plan.rules.map((r, i) => {
        const model = models.find((m) => m.id === r.model)!;
        const update = (v: Rule) =>
          set(plan.rules.map((a, n) => (i === n ? v : a)));
        return (
          <div className="block-box stack" key={i}>
            <div className="between">
              <label className="row">
                <input
                  type="checkbox"
                  checked={r.enabled}
                  onChange={() => update({ ...r, enabled: !r.enabled })}
                />
                Правило {i + 1}
              </label>
              <div className="row">
                {i > 0 && (
                  <button
                    className="icon"
                    aria-label="Повысить приоритет"
                    onClick={() => {
                      const copy = [...plan.rules];
                      copy.splice(i, 1);
                      copy.splice(i - 1, 0, r);
                      set(copy);
                    }}
                  >
                    <ArrowUp />
                  </button>
                )}
                {plan.rules.length > 1 && (
                  <button
                    className="icon"
                    aria-label="Удалить правило"
                    onClick={() => set(plan.rules.filter((_, k) => i !== k))}
                  >
                    <Trash2 />
                  </button>
                )}
              </div>
            </div>
            <select
              aria-label={"Модель " + (i + 1)}
              value={model.id}
              onChange={(e) => update(rule(e.target.value))}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} · v{m.version}
                </option>
              ))}
            </select>
            <p>{model.description}</p>
            <div className="grid2">
              {Object.entries(model.params).map(([k, s]) => (
                <Field
                  key={k}
                  type="number"
                  label={s.label}
                  min={s.low}
                  max={s.high}
                  step={s.integer ? 1 : 0.01}
                  value={r.params[k] ?? s.default}
                  onChange={(e) =>
                    update({
                      ...r,
                      params: { ...r.params, [k]: e.target.value },
                    })
                  }
                />
              ))}
            </div>
          </div>
        );
      })}
      {plan.rules.length < 8 && (
        <button
          className="btn"
          onClick={() => set([...plan.rules, rule(models[0].id)])}
        >
          <Plus />
          Добавить правило
        </button>
      )}
      <h3>Ограничения</h3>
      <div className="grid2">
        {(
          [
            ["floor", "Минимум, ₽"],
            ["ceiling", "Максимум, ₽"],
            ["cap", "Предел скидки, %"],
          ] as const
        ).map(([k, label]) => (
          <Field
            key={k}
            label={label}
            type="number"
            step=".01"
            min={k === "cap" ? 0 : 0.01}
            value={plan[k]}
            onChange={(e) => change({ ...plan, [k]: e.target.value })}
          />
        ))}
      </div>
    </div>
  );
}
