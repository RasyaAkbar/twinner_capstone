import { describe, expect, it } from 'vitest';

import { getAddedTaskOwners, getBaselineOptions, ownerOf } from './baselineOptions';
import {
  isConditionallyRequired,
  isFieldVisible,
  resetHiddenFields,
  upgradeParameters,
} from './situations';
import type { Baseline, BaselineResource, BaselineTask } from './types';

const member = (id: string, role: string, extra: Partial<BaselineResource> = {}): BaselineResource => ({
  resource_id: id,
  resource_name: `Anggota ${id}`,
  primary_role_id: role,
  secondary_role_ids: null,
  cross_role_capable: false,
  join_date: '2024-01-02',
  seniority: 'mid',
  ...extra,
});

const task = (id: string, role: string, extra: Partial<BaselineTask> = {}): BaselineTask => ({
  task_id: id,
  project_id: 'PRJ-001',
  feature_name: 'Fitur',
  task_name: `Task ${id}`,
  required_role_id: role,
  complexity_id: 'CX-M',
  priority_rank: 1,
  estimated_days: 3,
  phase: 'be_dev',
  planned_start: '2026-01-05',
  planned_finish: '2026-01-07',
  actual_start: null,
  actual_finish: null,
  status: 'not_started',
  qa_reject_count: 0,
  dod_fulfilled: false,
  ...extra,
});

const baseline = {
  projects: [],
  roles: [],
  resources: [
    member('RES-001', 'ROLE-BE'),
    member('RES-002', 'ROLE-BE'),
    member('RES-003', 'ROLE-FE', { secondary_role_ids: 'ROLE-BE', cross_role_capable: true }),
    member('RES-004', 'ROLE-FE', { secondary_role_ids: 'ROLE-BE' }),
  ],
  tasks: [
    task('TSK-0001', 'ROLE-BE', { status: 'in_progress', actual_start: '2026-01-02' }),
    task('TSK-0002', 'ROLE-BE', { priority_rank: 3 }),
    task('TSK-0003', 'ROLE-BE', { status: 'done' }),
  ],
  assignments: [
    { assignment_id: 'ASG-0001', task_id: 'TSK-0001', resource_id: 'RES-001', role_in_task: 'ROLE-BE', assigned_date: '2026-01-02', released_date: null, is_takeover: false },
    { assignment_id: 'ASG-0002', task_id: 'TSK-0002', resource_id: 'RES-001', role_in_task: 'ROLE-BE', assigned_date: '2026-01-02', released_date: null, is_takeover: false },
  ],
  task_dependencies: [],
} as unknown as Baseline;

const values = (options: { value: string }[] | null) => options?.map((option) => option.value);

describe('resolution members', () => {
  it('pengganti cuti memegang peran task terdampak dan bukan anggota yang cuti', () => {
    const options = getBaselineOptions(
      'replacement_resource_id', baseline, 'member_absence',
      { resource_id: 'RES-001', affected_task_ids: [] }, 'resolution.replacement_resource_id',
    );
    // RES-003 memegang BE sebagai peran sekunder (cross-role); RES-004 tidak cross-role.
    expect(values(options)).toEqual(['RES-002', 'RES-003']);
  });

  it('penolong overrun bukan pemilik task', () => {
    expect(ownerOf(baseline, 'TSK-0001')).toBe('RES-001');
    const options = getBaselineOptions(
      'resource_id', baseline, 'task_overrun', { task_id: 'TSK-0001' }, 'resolution.resource_id',
    );
    expect(values(options)).toEqual(['RES-002', 'RES-003']);
  });

  it('anggota yang memperbaiki bug tidak dibatasi peran', () => {
    const options = getBaselineOptions(
      'resource_id', baseline, 'critical_bug', {}, 'resolution.resource_id',
    );
    expect(values(options)).toEqual(['RES-001', 'RES-002', 'RES-003', 'RES-004']);
  });

  it('pemilik per task tambahan mengikuti perannya', () => {
    const rows = getAddedTaskOwners(baseline, {
      added_tasks: [
        { task_name: 'API', required_role_id: 'ROLE-BE', estimated_days: 2 },
        { task_name: '', required_role_id: '', estimated_days: '' },
      ],
    });
    expect(rows.map((row) => row.label)).toEqual(['API (ROLE-BE)', 'Task tambahan 2']);
    expect(values(rows[0].options)).toEqual(['RES-001', 'RES-002', 'RES-003']);
    expect(rows[1].options).toEqual([]);
  });
});

describe('upgradeParameters', () => {
  it('periode CR lama menjadi tanggal mulainya', () => {
    const upgraded = upgradeParameters('change_request', {
      project_id: 'PRJ-001',
      affected_period: { start: '2026-01-12', end: '2026-01-23' },
      target_date: '2026-01-30',
    });
    expect(upgraded).toEqual({
      project_id: 'PRJ-001',
      affected_start: '2026-01-12',
      target_date: '2026-01-30',
    });
  });

  it('mentor dan anggota perbaikan lama menjadi resolusi', () => {
    expect(upgradeParameters('new_member', { mentor_resource_id: 'RES-002', mentor_share: null }))
      .toEqual({ resolution: { mentor_resource_id: 'RES-002', mentor_share: null } });
    expect(upgradeParameters('new_member', { mentor_resource_id: null })).toEqual({});
    expect(upgradeParameters('critical_bug', { resource_id: 'RES-001', affected_task_ids: [] }))
      .toEqual({ affected_task_ids: [], resolution: { resource_id: 'RES-001' } });
  });
});

describe('priority change levels', () => {
  it('field tingkat task hanya tampil untuk tingkat task, task digantikan hanya untuk reshuffle', () => {
    const project = { level: 'project' };
    const addScope = { level: 'task', mode: 'add_scope' };
    const reshuffle = { level: 'task', mode: 'reshuffle' };
    expect(isFieldVisible('priority_change', 'new_priority_rank', project)).toBe(true);
    expect(isFieldVisible('priority_change', 'new_tasks', project)).toBe(false);
    expect(isFieldVisible('priority_change', 'new_priority_rank', addScope)).toBe(false);
    expect(isFieldVisible('priority_change', 'replaced_task_ids', addScope)).toBe(false);
    expect(isFieldVisible('priority_change', 'replaced_task_ids', reshuffle)).toBe(true);
    expect(isConditionallyRequired('priority_change', 'mode', reshuffle)).toBe(true);
    expect(isConditionallyRequired('priority_change', 'new_priority_rank', reshuffle)).toBe(false);
  });

  it('berpindah tingkat mengosongkan field yang tersembunyi', () => {
    const toTask = resetHiddenFields('priority_change', 'level', {
      level: 'task', new_priority_rank: 2, affected_task_ids: ['TSK-0001'], estimated_days: 3,
    });
    expect(toTask).toMatchObject({ new_priority_rank: null, affected_task_ids: [], estimated_days: null });
    const toAddScope = resetHiddenFields('priority_change', 'mode', {
      level: 'task', mode: 'add_scope', replaced_task_ids: ['TSK-0002'],
    });
    expect(toAddScope.replaced_task_ids).toEqual([]);
  });

  it('task yang prioritasnya diubah dipilih dari daftar, prioritasnya diisi angka', () => {
    const params = { project_id: 'PRJ-001' };
    const taskOptions = getBaselineOptions(
      'task_id', baseline, 'priority_change', params, 'reprioritized_tasks.0.task_id',
    );
    expect(values(taskOptions)).toEqual(['TSK-0001', 'TSK-0002']);
    // Null berarti field biasa (input angka), bukan pilihan.
    expect(getBaselineOptions(
      'priority_rank', baseline, 'priority_change', params, 'reprioritized_tasks.0.priority_rank',
    )).toBeNull();
    expect(getBaselineOptions(
      'priority_rank', baseline, 'priority_change', params, 'new_tasks.0.priority_rank',
    )).toBeNull();
  });

  it('task yang dapat digantikan berprioritas lebih rendah dari fitur yang masuk', () => {
    const options = getBaselineOptions('replaced_task_ids', baseline, 'priority_change', {
      project_id: 'PRJ-001',
      new_tasks: [{ task_name: 'Baru', required_role_id: 'ROLE-BE', estimated_days: 2, priority_rank: 2 }],
    });
    // TSK-0001 (prioritas 1) tidak lebih rendah; TSK-0003 sudah selesai.
    expect(values(options)).toEqual(['TSK-0002']);
  });
});
