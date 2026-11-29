
import { useState } from 'react';
import { BaselineDssPanel } from './baseline/BaselineDssPanel';
import { ScenarioDssPanel } from './scenario/ScenarioDssPanel';

const MODES = {
  global: {
    label: 'Global (baseline)',
  },
  scenario: {
    label: 'Per skenario',
  },
} as const;

type Mode = keyof typeof MODES;

export function DssPage() {
  const [mode, setMode] = useState<Mode>('global');

  return (
    <>
      <div
        className="segmented dss-mode-switch"
        role="group"
        aria-label="Mode DSS"
      >
        {(Object.keys(MODES) as Mode[]).map(key => (
          <button
            key={key}
            type="button"
            className={
              mode === key ? 'active' : undefined
            }
            aria-pressed={mode === key}
            onClick={() => setMode(key)}
          >
            {MODES[key].label}
          </button>
        ))}
      </div>

      {mode === 'global'
        ? <BaselineDssPanel />
        : <ScenarioDssPanel />}
    </>
  );
}
