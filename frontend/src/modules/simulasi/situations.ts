
import type {
  Situation,
  ParameterSchema,
  Parameters,
} from './types';

export const SITUATION_ORDER: Situation[] = [
  'change_request',
  'member_absence',
  'new_member',
  'member_rotation',
  'task_overrun',
  'task_blocker',
  'priority_change',
  'critical_bug',
];

export const SITUATION_LABELS: Record<Situation, string> = {
  change_request: 'Mid-sprint Change Request',
  member_absence: 'Member Absence',
  new_member: 'New Member',
  member_rotation: 'Member Rotation or Withdrawal',
  task_overrun: 'Task Overrun',
  task_blocker: 'Task Blocker',
  priority_change: 'Priority Change',
  critical_bug: 'Critical Bug',
};

export const FIELD_LABELS: Record<string, string> = {
  project_id: 'Proyek',
  resource_id: 'Anggota',
  role_id: 'Peran',
  task_id: 'Task',
  required_role_id: 'Peran yang dibutuhkan',
  added_tasks: 'Task yang ditambahkan',
  removed_task_ids: 'Task yang dikeluarkan',
  affected_start: 'Mulai periode terdampak',
  target_date: 'Tanggal target',
  task_name: 'Nama task',
  estimated_days: 'Estimasi hari kerja',

  absence_type: 'Jenis ketidakhadiran',
  absence_period: 'Periode ketidakhadiran',
  affected_task_ids: 'Task terdampak',

  seniority: 'Tingkat senioritas',
  join_date: 'Tanggal bergabung',
  onboarding_weeks: 'Durasi onboarding (minggu)',
  initial_capacity: 'Kapasitas awal',
  mentor_resource_id: 'Mentor',
  mentor_share: 'Alokasi kapasitas mentor',

  origin_project_id: 'Proyek asal',
  destination_project_id: 'Proyek tujuan',
  transfer_date: 'Tanggal perpindahan',
  existing_assignment_ids: 'Penugasan yang dilepas',

  original_days: 'Estimasi awal (hari)',
  revised_days: 'Estimasi baru (hari)',
  remaining_days: 'Sisa pekerjaan (hari)',

  blocking_task_id: 'Task penghambat',
  blocking_days: 'Durasi hambatan (hari)',
  independent_task_ids: 'Task independen',

  new_priority_rank: 'Prioritas baru',
  level: 'Tingkat perubahan',
  mode: 'Mode',
  new_tasks: 'Fitur baru',
  reprioritized_tasks: 'Task yang prioritasnya diubah',
  replaced_task_ids: 'Task yang digantikan',
  priority_rank: 'Prioritas (1 = tertinggi)',

  severity: 'Tingkat keparahan',
  fixing_days: 'Durasi perbaikan (hari)',

  start: 'Tanggal mulai',
  end: 'Tanggal selesai',

  // Resolusi (juga dipakai laporan, yang menampilkan parameter tanpa konteks formulir).
  resolution: 'Resolusi',
  added_task_owner_ids: 'Pemilik task tambahan',
  replacement_resource_id: 'Pengganti',
  independent_task_owner_id: 'Pengambil task independen',
  blocked_task_mode: 'Bantuan untuk task terblokir',
  blocked_task_resource_id: 'Anggota untuk task terblokir',
};

export const VALUE_LABELS: Record<string, string> = {
  planned_leave: 'Cuti terencana',
  sudden_leave: 'Cuti mendadak',
  maternity_leave: 'Cuti melahirkan',

  junior: 'Junior',
  middle: 'Middle',
  mid: 'Mid-level',
  senior: 'Senior',

  low: 'Rendah',
  medium: 'Sedang',
  high: 'Tinggi',
  critical: 'Kritis',

  project: 'Tingkat proyek',
  task: 'Tingkat task',
  add_scope: 'Tambah scope',
  reshuffle: 'Reshuffle (gantikan fitur lain)',
  helper: 'Penolong (helper)',
  replacement: 'Pengganti',
};

/** Field labels inside the optional resolution sub-section, per situation. */
export const RESOLUTION_LABELS: Partial<Record<Situation, Record<string, string>>> = {
  change_request: { added_task_owner_ids: 'Pemilik task tambahan' },
  member_absence: { replacement_resource_id: 'Pengganti selama ketidakhadiran' },
  new_member: {
    mentor_resource_id: 'Mentor',
    mentor_share: 'Alokasi kapasitas mentor',
  },
  member_rotation: { replacement_resource_id: 'Pengganti untuk task yang dilepas' },
  task_overrun: {
    mode: 'Jenis resolusi',
    resource_id: 'Anggota penolong atau pengganti',
  },
  task_blocker: {
    independent_task_owner_id: 'Pengambil task independen',
    blocked_task_mode: 'Bantuan untuk task terblokir',
    blocked_task_resource_id: 'Anggota untuk task terblokir',
  },
  critical_bug: { resource_id: 'Anggota yang memperbaiki' },
};

/** What the resolution does, and what happens without it. */
export const RESOLUTION_HINTS: Partial<Record<Situation, string>> = {
  change_request:
    'Tetapkan pemilik berperan sama untuk setiap task tambahan. Tanpa resolusi, task diambil ' +
    'anggota berperan sama yang paling longgar saat task siap.',
  member_absence:
    'Anggota berperan sama mengambil task terdampak mulai awal ketidakhadiran; task yang belum ' +
    'selesai kembali ke pemiliknya setelah periode berakhir. Tanpa resolusi, task menunggu.',
  new_member:
    'Mentor membimbing anggota baru selama onboarding dengan sebagian kapasitas hariannya. ' +
    'Tanpa resolusi, anggota baru tanpa mentor.',
  member_rotation:
    'Anggota berperan sama mengambil task yang dilepas mulai tanggal perpindahan. Tanpa ' +
    'resolusi, task diambil anggota berperan sama yang paling longgar.',
  task_overrun:
    'Penolong membantu dengan kapasitas yang tersisa dari task-nya sendiri; pengganti mengambil ' +
    'alih sisa pekerjaan. Keduanya harus memegang peran task.',
  task_blocker:
    'Isi salah satu atau keduanya: anggota berperan sama yang mengerjakan task independen yang ' +
    'belum mulai, dan penolong (mempersingkat blokir dan pekerjaannya) atau pengganti untuk ' +
    'task terblokir.',
  critical_bug:
    'Tanpa resolusi, pemilik task terdampak pertama yang memperbaiki bug. Isi resolusi untuk ' +
    'menugaskan anggota lain.',
};

/** Short explanation under a field: what it changes in the simulation. */
export const FIELD_HINTS: Partial<Record<Situation, Record<string, string>>> = {
  change_request: {
    affected_start:
      'Periode terdampak berlangsung dari tanggal ini sampai tanggal target. Task tambahan ' +
      'paling cepat dimulai pada tanggal ini.',
    target_date:
      'Akhir periode terdampak dan rencana selesai task tambahan. Target rilis proyek diundur ' +
      'ke tanggal ini bila lebih lambat dari target sekarang.',
  },
  member_absence: {
    absence_type: 'Semua jenis membuat kapasitas anggota 0 selama periode ketidakhadiran.',
  },
  member_rotation: {
    transfer_date:
      'Mulai tanggal ini task di proyek asal dilepas dan anggota tidak lagi mengerjakan ' +
      'proyek asal.',
  },
  task_overrun: {
    remaining_days:
      'Sisa pekerjaan pada tanggal mulai simulasi, dalam hari kerja satu orang. Untuk task ' +
      'yang belum mulai, sama dengan estimasi baru.',
  },
  priority_change: {
    level:
      'Tingkat proyek mengubah urutan prioritas proyek. Tingkat task menambah fitur atau ' +
      'mengubah prioritas task di dalam proyek.',
    estimated_days:
      'Mengganti estimasi setiap task terdampak dengan satu nilai; kosongkan untuk memakai ' +
      'estimasi baseline.',
    mode:
      'Tambah scope: task yang berjalan diselesaikan dulu, peluncuran dapat mundur. Reshuffle: ' +
      'fitur berprioritas lebih rendah digantikan dan langsung dipending.',
    replaced_task_ids:
      'Task ini (dan task yang bergantung padanya) langsung dipending, termasuk yang sedang ' +
      'berjalan.',
    target_date:
      'Target rilis proyek diganti tanggal ini. Jadwal tidak berubah, tetapi Schedule Variance ' +
      'skenario diukur terhadapnya.',
  },
  critical_bug: {
    affected_task_ids:
      'Task terbuka berhenti sampai perbaikan selesai. Task pertama yang dipilih menentukan ' +
      'pemilik yang memperbaiki bila resolusi kosong.',
  },
};

const PROJECT_LEVEL_FIELDS = ['new_priority_rank', 'affected_task_ids', 'estimated_days'];
const TASK_LEVEL_FIELDS = ['mode', 'new_tasks', 'reprioritized_tasks', 'replaced_task_ids'];

/** Fields that only apply to another choice (Priority Change level and mode) are hidden. */
export function isFieldVisible(
  situation: Situation,
  key: string,
  parameters: Parameters,
): boolean {
  if (situation !== 'priority_change') return true;
  const taskLevel = parameters.level === 'task';
  if (PROJECT_LEVEL_FIELDS.includes(key)) return !taskLevel;
  if (key === 'replaced_task_ids') return taskLevel && parameters.mode === 'reshuffle';
  if (TASK_LEVEL_FIELDS.includes(key)) return taskLevel;
  return true;
}

/** Required only for some choices; the backend checks them the same way. */
export function isConditionallyRequired(
  situation: Situation,
  key: string,
  parameters: Parameters,
): boolean {
  if (situation !== 'priority_change') return false;
  if (key === 'level') return true;
  if (key === 'new_priority_rank') return parameters.level !== 'task';
  if (key === 'mode') return parameters.level === 'task';
  if (key === 'replaced_task_ids') return parameters.mode === 'reshuffle';
  return false;
}

/**
 * Bring parameters saved in an older shape up to the current form fields, as the backend
 * reads them: the CR period becomes its start date (its end is the target date), and the
 * New Member mentor and Critical Bug fixer move into the resolution.
 */
export function upgradeParameters(
  situation: Situation,
  parameters: Parameters,
): Parameters {
  const next = { ...parameters };

  if (situation === 'change_request' && 'affected_period' in next) {
    const period = next.affected_period as { start?: unknown } | null;
    delete next.affected_period;
    if (next.affected_start === undefined && typeof period?.start === 'string') {
      next.affected_start = period.start;
    }
  }

  if (situation === 'new_member' && ('mentor_resource_id' in next || 'mentor_share' in next)) {
    const { mentor_resource_id: mentor, mentor_share: share } = next;
    delete next.mentor_resource_id;
    delete next.mentor_share;
    if (typeof mentor === 'string' && !next.resolution) {
      next.resolution = { mentor_resource_id: mentor, mentor_share: share ?? null };
    }
  }

  if (situation === 'critical_bug' && 'resource_id' in next) {
    const fixer = next.resource_id;
    delete next.resource_id;
    if (typeof fixer === 'string' && !next.resolution) {
      next.resolution = { resource_id: fixer };
    }
  }

  return next;
}

/** Reset fields hidden by a level or mode switch so stale values are not sent. */
export function resetHiddenFields(
  situation: Situation,
  key: string,
  parameters: Parameters,
): Parameters {
  if (situation !== 'priority_change') return parameters;
  if (key === 'level') {
    return parameters.level === 'task'
      ? { ...parameters, new_priority_rank: null, affected_task_ids: [], estimated_days: null }
      : {
          ...parameters,
          mode: null,
          new_tasks: [],
          reprioritized_tasks: [],
          replaced_task_ids: [],
        };
  }
  if (key === 'mode' && parameters.mode !== 'reshuffle') {
    return { ...parameters, replaced_task_ids: [] };
  }
  return parameters;
}

export function getFieldLabel(
  key: string,
  path?: string,
  situation?: Situation,
): string {
  if (path?.startsWith('resolution.') && situation) {
    const label = RESOLUTION_LABELS[situation]?.[key];
    if (label) return label;
  }
  return FIELD_LABELS[key] ??
    key.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase());
}

export function getValueLabel(value: string | number): string {
  return VALUE_LABELS[String(value)] ??
    String(value).replaceAll('_', ' ');
}

/**
 * Resolve local references generated by Pydantic.
 * Example: #/$defs/DateRange
 */
export function resolveSchema(
  schema: ParameterSchema,
  root: ParameterSchema,
): ParameterSchema {
  if (schema.$ref) {
    const segments = schema.$ref
      .replace(/^#\//, '')
      .split('/')
      .map((segment) =>
        segment.replaceAll('~1', '/').replaceAll('~0', '~'),
      );

    let target: unknown = root;

    for (const segment of segments) {
      if (!target || typeof target !== 'object') {
        return schema;
      }

      target = (target as Record<string, unknown>)[segment];
    }

    if (target && typeof target === 'object') {
      const { $ref: _ref, ...overrides } = schema;

      return resolveSchema(
        {
          ...(target as ParameterSchema),
          ...overrides,
        },
        root,
      );
    }
  }

  if (schema.anyOf) {
    const nonNull = schema.anyOf.find(
      (item) => item.type !== 'null',
    );

    if (nonNull) {
      const { anyOf: _anyOf, ...overrides } = schema;

      return {
        ...resolveSchema(nonNull, root),
        ...overrides,
      };
    }
  }

  if (schema.allOf) {
    const { allOf, ...overrides } = schema;

    return {
      ...Object.assign(
        {},
        ...allOf.map((item) => resolveSchema(item, root)),
      ),
      ...overrides,
    };
  }

  return schema;
}

/**
 * Generate empty form values without inventing
 * project IDs, resource IDs, or dates.
 */
export function createInitialValue(
  schema: ParameterSchema,
  root: ParameterSchema,
): unknown {
  const resolved = resolveSchema(schema, root);

  if (resolved.default !== undefined) {
    return structuredClone(resolved.default);
  }

  switch (resolved.type) {
    case 'object':
      return Object.fromEntries(
        Object.entries(resolved.properties ?? {}).map(
          ([key, field]) => [
            key,
            createInitialValue(field, root),
          ],
        ),
      );

    case 'array':
      return [];

    case 'boolean':
      return false;

    case 'integer':
    case 'number':
      return '';

    case 'string':
      return '';

    default:
      return null;
  }
}

export function createInitialParameters(
  schema: ParameterSchema,
): Parameters {
  const resolved = resolveSchema(schema, schema);

  return Object.fromEntries(
    Object.entries(resolved.properties ?? {}).map(
      ([key, field]) => [
        key,
        createInitialValue(field, schema),
      ],
    ),
  );
}

/**
 * Prepare form values before sending them to the API.
 * Empty fields are omitted so the backend can apply
 * defaults or return required-field validation errors.
 */
export function serializeParameters(
  parameters: Parameters,
): Parameters {
  function clean(value: unknown): unknown {
    if (value === '') return undefined;

    if (Array.isArray(value)) {
      return value
        .map(clean)
        .filter((item) => item !== undefined);
    }

    if (value !== null && typeof value === 'object') {
      return Object.fromEntries(
        Object.entries(value)
          .map(([key, item]) => [key, clean(item)])
          .filter(([, item]) => item !== undefined),
      );
    }

    return value;
  }

  return clean(parameters) as Parameters;
}
