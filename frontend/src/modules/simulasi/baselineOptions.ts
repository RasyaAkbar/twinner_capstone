
import type {
  Baseline,
  BaselineAssignment,
  BaselineResource,
  BaselineTask,
  Parameters,
  Situation,
} from './types';

export type FieldOption = {
  value: string;
  label: string;
};

const PROJECT_FIELDS = new Set([
  'project_id',
  'origin_project_id',
  'destination_project_id',
]);

const RESOURCE_FIELDS = new Set([
  'resource_id',
  'mentor_resource_id',
]);

const ROLE_FIELDS = new Set([
  'role_id',
  'required_role_id',
]);

const TASK_FIELDS = new Set([
  'task_id',
  'blocking_task_id',
  'affected_task_ids',
  'removed_task_ids',
  'independent_task_ids',
  'replaced_task_ids',
]);

// Task yang tidak dijadwalkan mesin (sama dengan backend `is_open`).
const UNSCHEDULED = new Set(['done', 'dropped', 'on_hold']);

export function getBaselineOptions(
  key: string,
  baseline: Baseline,
  situation: Situation,
  params: Parameters,
  path: string = key,
): FieldOption[] | null {
  // Resolution members: role-matching people only.
  if (path.startsWith('resolution.')) {
    const members = getResolutionMembers(key, baseline, situation, params);
    if (members !== null) return members;
  }

  // Projects
  if (PROJECT_FIELDS.has(key)) {
    let projects = baseline.projects;

    if (key === 'destination_project_id') {
      projects = projects.filter(
        (project) =>
          project.project_id !== params.origin_project_id &&
          project.status !== 'released',
      );
    }

    if (
      key === 'project_id' &&
      situation === 'priority_change'
    ) {
      projects = projects.filter(
        (project) => project.status !== 'released',
      );
    }

    return projects.map((project) => ({
      value: project.project_id,
      label: `${project.project_name} (${project.project_id})`,
    }));
  }

  // Resources
  if (RESOURCE_FIELDS.has(key)) {
    return baseline.resources.map(memberOption);
  }

  // Roles
  if (ROLE_FIELDS.has(key)) {
    return baseline.roles.map((role) => ({
      value: role.role_id,
      label: role.role_name,
    }));
  }

  // Priority Change tingkat task: task proyek yang prioritasnya diubah atau digantikan.
  if (
    situation === 'priority_change' &&
    (
      key === 'replaced_task_ids' ||
      (key === 'task_id' && path.startsWith('reprioritized_tasks.'))
    )
  ) {
    let tasks = baseline.tasks.filter(
      (task) => task.project_id === params.project_id && !UNSCHEDULED.has(task.status),
    );
    if (key === 'replaced_task_ids') {
      const raised = new Set(reprioritized(params).map((item) => item.task_id));
      const top = incomingTopRank(params);
      tasks = tasks.filter(
        (task) => !raised.has(task.task_id) && (top === null || task.priority_rank > top),
      );
    }
    return tasks.map((task) => ({
      value: task.task_id,
      label: `${task.task_id} · ${task.task_name} (prioritas ${task.priority_rank})`,
    }));
  }

  // Tasks
  if (TASK_FIELDS.has(key)) {
    let tasks = baseline.tasks;

    const allowClosed =
      situation === 'critical_bug' ||
      key === 'blocking_task_id';

    if (!allowClosed) {
      tasks = tasks.filter(
        (task) =>
          task.status !== 'done' &&
          task.status !== 'dropped',
      );
    }

    if (
      key === 'removed_task_ids' ||
      (
        key === 'affected_task_ids' &&
        situation === 'priority_change'
      )
    ) {
      tasks = tasks.filter(
        (task) => task.project_id === params.project_id,
      );
    }

    if (
      key === 'affected_task_ids' &&
      situation === 'member_absence'
    ) {
      const assignedIds = new Set(
        baseline.assignments
          .filter(
            (assignment) =>
              assignment.resource_id === params.resource_id,
          )
          .map((assignment) => assignment.task_id),
      );

      tasks = tasks.filter(
        (task) => assignedIds.has(task.task_id),
      );
    }

    if (key === 'blocking_task_id') {
      const dependencyIds = new Set(
        baseline.task_dependencies
          .filter(
            (dependency) =>
              dependency.task_id === params.task_id,
          )
          .map((dependency) => dependency.depends_on_task_id),
      );

      tasks = tasks.filter(
        (task) => dependencyIds.has(task.task_id),
      );
    }

    if (key === 'independent_task_ids') {
      const blocked = new Set<string>();
      const queue: string[] = [];

      if (typeof params.task_id === 'string') {
        queue.push(params.task_id);
      }

      while (queue.length) {
        const current = queue.shift()!;

        if (blocked.has(current)) continue;

        blocked.add(current);

        for (const dependency of baseline.task_dependencies) {
          if (dependency.depends_on_task_id === current) {
            queue.push(dependency.task_id);
          }
        }
      }

      tasks = tasks.filter(
        (task) => !blocked.has(task.task_id),
      );
    }

    return tasks.map((task) => ({
      value: task.task_id,
      label: `${task.task_id} · ${task.task_name}`,
    }));
  }

  // Existing assignments for member rotation
  if (key === 'existing_assignment_ids') {
    return baseline.assignments
      .filter((assignment) => {
        const task = baseline.tasks.find(
          (item) => item.task_id === assignment.task_id,
        );

        const matchesMember =
          assignment.resource_id === params.resource_id;

        const matchesProject =
          task?.project_id === params.origin_project_id;

        const isAvailable =
          !assignment.released_date ||
          typeof params.transfer_date !== 'string' ||
          assignment.released_date >= params.transfer_date;

        return matchesMember && matchesProject && isAvailable;
      })
      .map((assignment) => {
        const task = baseline.tasks.find(
          (item) => item.task_id === assignment.task_id,
        );

        return {
          value: assignment.assignment_id,
          label: `${assignment.assignment_id} · ${task?.task_name ?? assignment.task_id}`,
        };
      });
  }

  // Not a baseline entity field.
  return null;
}

// --- resolusi ------------------------------------------------------------------------------------

/**
 * Members offered for a resolution field: they hold the role of every task the resolution
 * handles (primary role, or secondary role when cross-role capable) and are not the member
 * the situation is about. Null for fields that are not role-limited (mentor, bug fixer).
 */
export function getResolutionMembers(
  key: string,
  baseline: Baseline,
  situation: Situation,
  params: Parameters,
): FieldOption[] | null {
  const tasks = (ids: unknown[]) =>
    ids
      .map((id) => baseline.tasks.find((task) => task.task_id === id))
      .filter((task): task is BaselineTask => task !== undefined);

  if (situation === 'member_absence' && key === 'replacement_resource_id') {
    const affected = stringList(params.affected_task_ids);
    const handed = affected.length
      ? tasks(affected)
      : activeTasks(baseline, String(params.resource_id ?? ''));
    return membersFor(baseline, handed, [params.resource_id]);
  }

  if (situation === 'member_rotation' && key === 'replacement_resource_id') {
    const member = String(params.resource_id ?? '');
    let released: BaselineTask[];
    if (!params.destination_project_id) {
      released = activeTasks(baseline, member);
    } else if (stringList(params.existing_assignment_ids).length) {
      released = tasks(
        stringList(params.existing_assignment_ids).map(
          (id) => baseline.assignments.find((a) => a.assignment_id === id)?.task_id,
        ),
      );
    } else {
      released = activeTasks(baseline, member).filter(
        (task) => task.project_id === params.origin_project_id,
      );
    }
    return membersFor(baseline, released, [member]);
  }

  if (situation === 'task_overrun' && key === 'resource_id') {
    const handled = tasks([params.task_id]);
    return membersFor(baseline, handled, [ownerOf(baseline, String(params.task_id ?? ''))]);
  }

  if (situation === 'task_blocker') {
    const owner = ownerOf(baseline, String(params.task_id ?? ''));
    if (key === 'independent_task_owner_id') {
      const unstarted = tasks(stringList(params.independent_task_ids)).filter(
        (task) => !UNSCHEDULED.has(task.status) && !isStarted(task),
      );
      return membersFor(baseline, unstarted, [owner]);
    }
    if (key === 'blocked_task_resource_id') {
      return membersFor(baseline, tasks([params.task_id]), [owner]);
    }
  }

  return null;
}

/** Owners offered for each added task of a change request, in the same order. */
export function getAddedTaskOwners(
  baseline: Baseline,
  params: Parameters,
): Array<{ label: string; options: FieldOption[] }> {
  const added = Array.isArray(params.added_tasks) ? params.added_tasks : [];
  return added.map((item, index) => {
    const task = (item ?? {}) as Parameters;
    const role = String(task.required_role_id ?? '');
    const name = String(task.task_name ?? '').trim() || `Task tambahan ${index + 1}`;
    return {
      label: role ? `${name} (${role})` : name,
      options: role
        ? baseline.resources.filter((r) => holdsRole(r, role)).map(memberOption)
        : [],
    };
  });
}

export function holdsRole(resource: BaselineResource, roleId: string): boolean {
  const secondary = (resource.secondary_role_ids ?? '').split(';');
  return (
    resource.primary_role_id === roleId ||
    (resource.cross_role_capable && secondary.includes(roleId))
  );
}

/** Task owner: the latest active assignment, as the simulation engine reads it. */
export function ownerOf(baseline: Baseline, taskId: string): string | null {
  const active = baseline.assignments.filter(
    (a) => a.task_id === taskId && !a.released_date,
  );
  return latest(active)?.resource_id ?? null;
}

function latest(assignments: BaselineAssignment[]): BaselineAssignment | undefined {
  return [...assignments].sort((a, b) => {
    const left = [a.assigned_date, Number(a.is_takeover), a.assignment_id].join('|');
    const right = [b.assigned_date, Number(b.is_takeover), b.assignment_id].join('|');
    return left < right ? -1 : left > right ? 1 : 0;
  }).at(-1);
}

function activeTasks(baseline: Baseline, resourceId: string): BaselineTask[] {
  const ids = new Set(
    baseline.assignments
      .filter((a) => a.resource_id === resourceId && !a.released_date)
      .map((a) => a.task_id),
  );
  return baseline.tasks.filter(
    (task) => ids.has(task.task_id) && !UNSCHEDULED.has(task.status),
  );
}

function membersFor(
  baseline: Baseline,
  tasks: BaselineTask[],
  exclude: unknown[],
): FieldOption[] {
  const roles = [...new Set(tasks.map((task) => task.required_role_id))];
  return baseline.resources
    .filter(
      (resource) =>
        !exclude.includes(resource.resource_id) &&
        roles.every((role) => holdsRole(resource, role)),
    )
    .map(memberOption);
}

function memberOption(resource: BaselineResource): FieldOption {
  return {
    value: resource.resource_id,
    label: `${resource.resource_name} (${resource.primary_role_id})`,
  };
}

function isStarted(task: BaselineTask): boolean {
  return task.actual_start !== null || task.status === 'in_progress' || task.status === 'in_qa';
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [];
}

function reprioritized(params: Parameters): Array<{ task_id: string; priority_rank: number }> {
  const items = Array.isArray(params.reprioritized_tasks) ? params.reprioritized_tasks : [];
  return items
    .map((item) => (item ?? {}) as Parameters)
    .filter((item) => typeof item.task_id === 'string')
    .map((item) => ({
      task_id: item.task_id as string,
      priority_rank: Number(item.priority_rank),
    }));
}

/** Highest priority (smallest rank) among new and reprioritized tasks, if any is filled. */
function incomingTopRank(params: Parameters): number | null {
  const fresh = Array.isArray(params.new_tasks) ? params.new_tasks : [];
  const ranks = [
    ...fresh.map((item) => Number(((item ?? {}) as Parameters).priority_rank)),
    ...reprioritized(params).map((item) => item.priority_rank),
  ].filter((rank) => Number.isFinite(rank) && rank >= 1);
  return ranks.length ? Math.min(...ranks) : null;
}

// Task Overrun must use the estimate from the scenario's own snapshot.
export function withOriginalTaskEstimate(
  baseline: Baseline,
  situation: Situation,
  parameters: Parameters,
): Parameters {
  if (situation !== 'task_overrun') return parameters;

  const task = baseline.tasks.find(
    (item) => item.task_id === parameters.task_id,
  );
  const estimate = task?.estimated_days;
  const original = typeof estimate === 'number' &&
    Number.isFinite(estimate) && estimate > 0 ? estimate : '';

  if (parameters.original_days === original ||
      (original === '' && parameters.original_days === undefined)) {
    return parameters;
  }
  return { ...parameters, original_days: original };
}
