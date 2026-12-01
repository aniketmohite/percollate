import { api, ApiError } from '../api/client'
import type { Project } from '../types/api'

/** Deleting is refused by the server while an analysis or calculation is still running. */
export function deleteErrorText(e: unknown): string | null {
  if (e instanceof ApiError && e.status === 409) return 'Percollate is still working on this project. Try again when the analysis or calculation has finished.'
  return null
}

/** Start over: the project and everything in it is deleted, and an empty project with the same name takes its place. */
export async function startOver(project: Pick<Project, 'id' | 'name'>): Promise<Project> {
  await api.deleteProject(project.id)
  return api.createProject(project.name)
}
