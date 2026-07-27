import { cn } from "@/lib/utils";

/**
 * Native radios in a fieldset, styled by `:has(:checked)`. Rung 3: the platform already gives
 * arrow-key navigation, grouping and screen-reader semantics — no primitive needed.
 */
export function RadioCards<T extends string>({
  name,
  legend,
  value,
  onChange,
  options,
  className,
}: {
  name: string;
  legend: string;
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string; hint?: string }[];
  className?: string;
}) {
  return (
    <fieldset className={className}>
      <legend className="eyebrow mb-2">{legend}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map((o) => (
          <label
            key={o.value}
            className={cn(
              "group flex cursor-pointer gap-2.5 rounded-[3px] border border-hairline bg-ink-raised p-3 transition-colors",
              // selection is achromatic on purpose: --signal means "live", not "picked"
              "has-checked:border-bone/50 has-checked:bg-ink",
              "has-focus-visible:outline-2 has-focus-visible:outline-signal",
            )}
          >
            <input
              type="radio"
              name={name}
              value={o.value}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
              className="sr-only"
            />
            {/* the state is carried by fill, not hue (§9 color-not-only) */}
            <span
              aria-hidden
              className="mt-0.5 grid size-3.5 shrink-0 place-items-center rounded-[2px] border border-bone-dim"
            >
              <span className="size-1.5 rounded-[1px] bg-bone opacity-0 group-has-checked:opacity-100" />
            </span>
            <span className="min-w-0">
              <span className="block font-display text-[13px] font-medium">{o.label}</span>
              {o.hint ? <span className="mt-1 block text-[12px] text-bone-dim">{o.hint}</span> : null}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
