import { useId } from 'react';

import type {
  Baseline,
  ParameterSchema,
  Parameters,
  SituationInfo,
} from './types';

import {
  resolveSchema,
  createInitialValue,
  getFieldLabel,
  getValueLabel,
  isFieldVisible,
  isConditionallyRequired,
  resetHiddenFields,
  FIELD_HINTS,
  RESOLUTION_HINTS,
} from './situations';

import {
  getAddedTaskOwners,
  getBaselineOptions,
  withOriginalTaskEstimate,
} from './baselineOptions';
import { getFieldErrors, type FieldErrors } from './validation';

import './scenarioForm.css';

export type Draft = {
  name: string;
  parameters: Parameters;
};

type Props = {
  baseline: Baseline;
  situation: SituationInfo;
  draft: Draft;
  errors: FieldErrors;
  disabled?: boolean;
  onChange: (draft: Draft) => void;
};

export function ScenarioForm({
  baseline,
  situation,
  draft,
  errors,
  disabled = false,
  onChange,
}: Props) {
  const schema = situation.parameters_schema;
  const root = resolveSchema(schema, schema);
  const resolutionSchema = root.properties?.resolution;
  const fields = Object.entries(root.properties ?? {}).filter(
    ([key]) =>
      key !== 'resolution' &&
      isFieldVisible(situation.situation, key, draft.parameters),
  );

  function update(parameters: Parameters) {
    onChange({
      ...draft,
      parameters: withOriginalTaskEstimate(
        baseline, situation.situation, parameters,
      ),
    });
  }

  return (
    <fieldset className="sim-form-fields" disabled={disabled}>
      <div className="sim-form">
        <div className="form-grid">
          <label className="field field-wide">
            <span>Nama skenario *</span>
            <input
              value={draft.name}
              placeholder="Masukkan nama skenario"
              aria-invalid={Boolean(errors.name?.length)}
              onChange={(e) =>
                onChange({
                  ...draft,
                  name: e.target.value,
                })
              }
            />
            <ErrorMessages messages={errors.name ?? []} />
          </label>

          <LockedField
            label="Situasi keputusan"
            value={situation.label}
            status="Terkunci"
            hint={situation.description}
            wide
          />

          {fields.map(
            ([key, field]) => (
              <ParameterField
                key={key}
                fieldKey={key}
                path={key}
                schema={field}
                rootSchema={schema}
                baseline={baseline}
                situation={situation}
                parameters={draft.parameters}
                value={draft.parameters[key]}
                required={
                  root.required?.includes(key) ||
                  isConditionallyRequired(situation.situation, key, draft.parameters)
                }
                errors={errors}
                onChange={(value) => {
                  let parameters: Parameters = resetHiddenFields(
                    situation.situation,
                    key,
                    { ...draft.parameters, [key]: value },
                  );

                  if (key === 'added_tasks') {
                    parameters = withAlignedOwners(
                      draft.parameters, parameters,
                    );
                  }

                  // Clear dependent selections.
                  if (key === 'project_id') {
                    if (situation.situation === 'change_request') {
                      parameters.removed_task_ids = [];
                    }

                    if (situation.situation === 'priority_change') {
                      parameters.affected_task_ids = [];
                      parameters.reprioritized_tasks = [];
                      parameters.replaced_task_ids = [];
                    }
                  }

                  if (key === 'resource_id') {
                    if (situation.situation === 'member_absence') {
                      parameters.affected_task_ids = [];
                    }

                    if (situation.situation === 'member_rotation') {
                      parameters.existing_assignment_ids = [];
                    }
                  }

                  if (key === 'origin_project_id') {
                    parameters.destination_project_id = null;
                    parameters.existing_assignment_ids = [];
                  }

                  if (
                    key === 'transfer_date' &&
                    situation.situation === 'member_rotation'
                  ) {
                    parameters.existing_assignment_ids = [];
                  }

                  if (
                    key === 'task_id' &&
                    situation.situation === 'task_blocker'
                  ) {
                    parameters.blocking_task_id = null;
                    parameters.independent_task_ids = [];
                  }

                  update(parameters);
                }}
              />
            ),
          )}

          {resolutionSchema && (
            <ResolutionSection
              schema={resolutionSchema}
              rootSchema={schema}
              baseline={baseline}
              situation={situation}
              parameters={draft.parameters}
              errors={errors}
              onChange={(resolution) =>
                update({ ...draft.parameters, resolution })
              }
            />
          )}

          <ErrorMessages messages={errors._form ?? []} />
        </div>
      </div>
    </fieldset>
  );
}

/** Keep one owner per added task (CR resolution) when tasks are added or removed. */
function withAlignedOwners(before: Parameters, after: Parameters): Parameters {
  const resolution = after.resolution;
  if (!resolution || typeof resolution !== 'object') return after;
  const owners = (resolution as Parameters).added_task_owner_ids;
  if (!Array.isArray(owners)) return after;

  const previous = Array.isArray(before.added_tasks) ? before.added_tasks : [];
  const next = Array.isArray(after.added_tasks) ? after.added_tasks : [];
  const aligned = [...owners];
  if (next.length < previous.length) {
    const removed = previous.findIndex((item, index) => next[index] !== item);
    aligned.splice(removed === -1 ? next.length : removed, previous.length - next.length);
  }
  while (aligned.length < next.length) aligned.push(null);
  aligned.length = next.length;
  return {
    ...after,
    resolution: { ...(resolution as Parameters), added_task_owner_ids: aligned },
  };
}

type ResolutionProps = {
  schema: ParameterSchema;
  rootSchema: ParameterSchema;
  baseline: Baseline;
  situation: SituationInfo;
  parameters: Parameters;
  errors: FieldErrors;
  onChange: (value: Parameters | null) => void;
};

/**
 * Optional resolution: off sends `resolution: null`. When switched on, its own required
 * fields must be filled, like any other parameter.
 */
function ResolutionSection({
  schema,
  rootSchema,
  baseline,
  situation,
  parameters,
  errors,
  onChange,
}: ResolutionProps) {
  const id = useId();
  const value = parameters.resolution;
  const enabled = value !== null && typeof value === 'object' && !Array.isArray(value);
  const current = enabled ? (value as Parameters) : {};
  const resolved = resolveSchema(schema, rootSchema);
  const hint = RESOLUTION_HINTS[situation.situation];

  function initial(): Parameters {
    const empty = createInitialValue(
      { ...resolved, default: undefined },
      rootSchema,
    ) as Parameters;
    if (situation.situation === 'change_request') {
      const added = Array.isArray(parameters.added_tasks) ? parameters.added_tasks : [];
      empty.added_task_owner_ids = added.map(() => null);
    }
    return empty;
  }

  return (
    <fieldset className="field-wide sim-subform sim-resolution">
      <legend>Resolusi <small>opsional</small></legend>

      {hint && <small className="sim-field-hint">{hint}</small>}

      <label className="field-check field-toggle sim-resolution-toggle" htmlFor={id}>
        <input
          id={id}
          type="checkbox"
          checked={enabled}
          onChange={(e) => onChange(e.target.checked ? initial() : null)}
        />
        <span>Gunakan resolusi</span>
      </label>

      {enabled && (
        <div className="form-grid">
          {situation.situation === 'change_request' ? (
            <AddedTaskOwners
              baseline={baseline}
              parameters={parameters}
              owners={current.added_task_owner_ids}
              errors={errors}
              onChange={(owners) =>
                onChange({ ...current, added_task_owner_ids: owners })
              }
            />
          ) : (
            Object.entries(resolved.properties ?? {}).map(([key, child]) => (
              <ParameterField
                key={key}
                fieldKey={key}
                path={`resolution.${key}`}
                schema={child}
                rootSchema={rootSchema}
                baseline={baseline}
                situation={situation}
                parameters={parameters}
                value={current[key]}
                required={resolved.required?.includes(key)}
                errors={errors}
                onChange={(next) => onChange({ ...current, [key]: next })}
              />
            ))
          )}
        </div>
      )}

      <ErrorMessages messages={getFieldErrors(errors, 'resolution')} />
    </fieldset>
  );
}

function AddedTaskOwners({
  baseline,
  parameters,
  owners,
  errors,
  onChange,
}: {
  baseline: Baseline;
  parameters: Parameters;
  owners: unknown;
  errors: FieldErrors;
  onChange: (owners: Array<string | null>) => void;
}) {
  const rows = getAddedTaskOwners(baseline, parameters);
  const values = rows.map((_, index) => {
    const owner = Array.isArray(owners) ? owners[index] : null;
    return typeof owner === 'string' ? owner : null;
  });
  const path = 'resolution.added_task_owner_ids';

  if (!rows.length) {
    return (
      <small className="field-wide sim-field-hint">
        Tambahkan task pada daftar task yang ditambahkan untuk memilih pemiliknya.
      </small>
    );
  }

  return (
    <>
      {rows.map((row, index) => (
        <label className="field" key={index}>
          <span>{row.label} *</span>
          <select
            value={values[index] ?? ''}
            aria-invalid={getFieldErrors(errors, `${path}.${index}`).length > 0}
            onChange={(e) =>
              onChange(values.map((v, i) => (i === index ? e.target.value || null : v)))
            }
          >
            <option value="">Pilih pemilik</option>
            {row.options.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          {row.options.length === 0 && (
            <small>Isi peran task untuk melihat anggota yang memegangnya.</small>
          )}
          <ErrorMessages messages={getFieldErrors(errors, `${path}.${index}`)} />
        </label>
      ))}
      <div className="field-wide">
        <ErrorMessages messages={getFieldErrors(errors, path)} />
      </div>
    </>
  );
}

function FieldHint({ text }: { text?: string }) {
  return text ? <small className="sim-field-hint">{text}</small> : null;
}

type FieldProps = {
  fieldKey: string;
  path: string;
  schema: ParameterSchema;
  rootSchema: ParameterSchema;
  baseline: Baseline;
  situation: SituationInfo;
  parameters: Parameters;
  value: unknown;
  required?: boolean;
  errors: FieldErrors;
  onChange: (value: unknown) => void;
};

function ErrorMessages({
  messages,
}: {
  messages: string[];
}) {
  if (!messages.length) return null;

  return (
    <div className="sim-field-errors" role="alert">
      {messages.map((message, index) => (
        <small key={index}>{message}</small>
      ))}
    </div>
  );
}

function LockedField({ label, value, status, hint, placeholder, wide = false, messages = [] }: {
  label: string;
  value: string;
  status: string;
  hint: string;
  placeholder?: string;
  wide?: boolean;
  messages?: string[];
}) {
  const id = useId();
  return (
    <div className={`field sim-locked-field${wide ? ' field-wide' : ''}`}>
      <label className="sim-locked-label" htmlFor={id}>
        <span>{label}</span>
        <small>{status}</small>
      </label>
      <div className="sim-locked-control">
        <input id={id} value={value} placeholder={placeholder} disabled readOnly
          aria-invalid={messages.length > 0} aria-describedby={`${id}-hint`} />
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
          strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="5" y="10" width="14" height="11" rx="2" />
          <path d="M8 10V7a4 4 0 0 1 8 0v3" />
          <path d="M12 14v3" />
        </svg>
      </div>
      <small id={`${id}-hint`}>{hint}</small>
      <ErrorMessages messages={messages} />
    </div>
  );
}

function ParameterField(props: FieldProps) {
  const {
    fieldKey,
    path,
    rootSchema,
    baseline,
    situation,
    parameters,
    value,
    required,
    errors,
    onChange,
  } = props;

  const inputId = useId();
  const schema = resolveSchema(props.schema, rootSchema);
  const label = getFieldLabel(fieldKey, path, situation.situation);
  const messages = getFieldErrors(errors, path);
  const hint = FIELD_HINTS[situation.situation]?.[path];

  const options = getBaselineOptions(
    fieldKey,
    baseline,
    situation.situation,
    parameters,
    path,
  );

  const textValue =
    value === null || value === undefined
      ? ''
      : String(value);

  const invalid = messages.length > 0;

  if (situation.situation === 'task_overrun' && path === 'original_days') {
    const original = withOriginalTaskEstimate(
      baseline, situation.situation, parameters,
    ).original_days;
    return (
      <LockedField
        label={label}
        value={typeof original === 'number' ? String(original) : ''}
        status="Otomatis"
        placeholder="Pilih task terlebih dahulu"
        hint={parameters.task_id && typeof original !== 'number'
          ? 'Estimasi awal tidak tersedia pada snapshot.'
          : 'Diambil dari data task dan tidak dapat diubah.'}
        messages={messages}
      />
    );
  }

  // Nested objects, such as absence_period.
  if (schema.type === 'object') {
    const objectValue =
      value !== null &&
      typeof value === 'object' &&
      !Array.isArray(value)
        ? (value as Parameters)
        : {};

    return (
      <fieldset className="field-wide sim-subform">
        <legend>
          {label}{required ? ' *' : ''}
        </legend>

        <FieldHint text={hint} />

        <div className="form-grid">
          {Object.entries(schema.properties ?? {}).map(
            ([key, child]) => (
              <ParameterField
                {...props}
                key={key}
                fieldKey={key}
                path={`${path}.${key}`}
                schema={child}
                value={objectValue[key]}
                required={schema.required?.includes(key)}
                onChange={(next) =>
                  onChange({
                    ...objectValue,
                    [key]: next,
                  })
                }
              />
            ),
          )}
        </div>

        <ErrorMessages messages={messages} />
      </fieldset>
    );
  }

  // Arrays: task selections and repeatable objects.
  if (schema.type === 'array') {
    const values = Array.isArray(value) ? value : [];
    const itemSchema = schema.items ?? {};
    const resolvedItem = resolveSchema(itemSchema, rootSchema);

    if (options !== null) {
      return (
        <fieldset className="field-wide sim-subform">
          <legend>
            {label}{required ? ' *' : ''}
          </legend>

          <FieldHint text={hint} />

          <small className="sim-selection-count">
            {values.length} dipilih
          </small>

          <div className="check-list sim-option-list">
            {options.map((option) => (
              <label
                className="field-check"
                key={option.value}
              >
                <input
                  type="checkbox"
                  checked={values.includes(option.value)}
                  onChange={(e) =>
                    onChange(
                      e.target.checked
                        ? [...values, option.value]
                        : values.filter(
                            (item) => item !== option.value,
                          ),
                    )
                  }
                />
                <span>{option.label}</span>
              </label>
            ))}

            {options.length === 0 && (
              <small>Tidak ada pilihan yang tersedia.</small>
            )}
          </div>

          {values
            .filter((item) =>
              !options.some((option) => option.value === item),
            )
            .map((item) => (
              <div key={String(item)} className="sim-array-item">
                <small>Pilihan sebelumnya: {String(item)}</small>
                <button
                  type="button"
                  className="button button-ghost"
                  onClick={() =>
                    onChange(values.filter((v) => v !== item))
                  }
                >
                  Hapus
                </button>
              </div>
            ))}

          <ErrorMessages messages={messages} />

          {values.map((_, index) => (
            <ErrorMessages
              key={index}
              messages={getFieldErrors(errors, `${path}.${index}`)}
            />
          ))}
        </fieldset>
      );
    }

    return (
      <fieldset className="field-wide sim-subform">
        <legend>
          {label}{required ? ' *' : ''}
        </legend>

        {values.map((item, index) => (
          <div className="sim-array-item" key={index}>
            <div className="sim-array-heading">
              <strong>Item {index + 1}</strong>

              <button
                type="button"
                className="button button-ghost"
                onClick={() =>
                  onChange(values.filter((_, i) => i !== index))
                }
              >
                Hapus
              </button>
            </div>

            <ParameterField
              {...props}
              fieldKey={
                resolvedItem.type === 'object'
                  ? `Item ${index + 1}`
                  : fieldKey
              }
              path={`${path}.${index}`}
              schema={itemSchema}
              value={item}
              required
              onChange={(next) =>
                onChange(
                  values.map((old, i) =>
                    i === index ? next : old,
                  ),
                )
              }
            />
          </div>
        ))}

        <button
          type="button"
          className="button button-ghost"
          disabled={
            schema.maxItems !== undefined &&
            values.length >= schema.maxItems
          }
          onClick={() =>
            onChange([
              ...values,
              createInitialValue(itemSchema, rootSchema),
            ])
          }
        >
          + Tambah item
        </button>

        <ErrorMessages messages={messages} />
      </fieldset>
    );
  }

  // Entity dropdowns and enum options.
  if (options !== null || schema.enum) {
    const choices =
      options ??
      schema.enum!.map((item) => ({
        value: String(item),
        label: getValueLabel(item),
      }));

    return (
      <label className="field" htmlFor={inputId}>
        <span>{label}{required ? ' *' : ''}</span>

        <select
          id={inputId}
          value={textValue}
          aria-invalid={invalid}
          onChange={(e) => {
            const raw = e.target.value;

            if (!raw) {
              onChange(required ? '' : null);
            } else if (
              schema.type === 'number' ||
              schema.type === 'integer'
            ) {
              onChange(Number(raw));
            } else {
              onChange(raw);
            }
          }}
        >
          <option value="">Pilih {label.toLowerCase()}</option>

          {textValue &&
            !choices.some((choice) => choice.value === textValue) && (
              <option value={textValue}>
                {textValue} (pilihan sebelumnya)
              </option>
            )}

          {choices.map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choice.label}
            </option>
          ))}
        </select>

        {choices.length === 0 && (
          <small>Tidak ada pilihan yang tersedia.</small>
        )}

        <FieldHint text={hint} />
        <ErrorMessages messages={messages} />
      </label>
    );
  }

  // Boolean fields.
  if (schema.type === 'boolean') {
    return (
      <div className="field">
        <label className="field-check">
          <input
            type="checkbox"
            checked={Boolean(value)}
            onChange={(e) => onChange(e.target.checked)}
          />
          <span>{label}</span>
        </label>

        <ErrorMessages messages={messages} />
      </div>
    );
  }

  // Numeric, date and text fields.
  const isNumeric =
    schema.type === 'number' ||
    schema.type === 'integer';

  const inputType = isNumeric
    ? 'number'
    : schema.format === 'date'
      ? 'date'
      : 'text';

  return (
    <label className="field" htmlFor={inputId}>
      <span>{label}{required ? ' *' : ''}</span>

      <input
        id={inputId}
        type={inputType}
        value={textValue}
        aria-invalid={invalid}
        min={isNumeric ? schema.minimum : undefined}
        max={isNumeric ? schema.maximum : undefined}
        step={
          isNumeric
            ? schema.type === 'integer' ? 1 : 'any'
            : undefined
        }
        maxLength={schema.maxLength}
        placeholder={
          inputType === 'text'
            ? `Masukkan ${label.toLowerCase()}`
            : undefined
        }
        onChange={(e) => {
          const raw = e.target.value;

          onChange(
            raw === ''
              ? required ? '' : null
              : isNumeric ? Number(raw) : raw,
          );
        }}
      />

      <FieldHint text={hint} />
      <ErrorMessages messages={messages} />
    </label>
  );
}
