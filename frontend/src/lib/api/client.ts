/**
 * The typed API client. Request and response types are generated from the backend's OpenAPI
 * schema (`pnpm run api:types`), never written by hand; `pnpm run api:check` fails if they drift.
 *
 * Every error the API returns is an RFC 9457 problem document with a stable `code`. Callers
 * branch on `code`, never on message text, and display `detail` as plain text only.
 */
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Problem = Schemas["Problem"];

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export const api = createClient<paths>({ baseUrl: API_BASE_URL });

/** A failed request, as a problem document: from the API, or built here for a network failure. */
export class ApiError extends Error {
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.detail);
    this.name = "ApiError";
    this.problem = problem;
  }

  get code(): string {
    return this.problem.code;
  }

  get status(): number {
    return this.problem.status;
  }
}

function isProblem(value: unknown): value is Problem {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as Problem).code === "string" &&
    typeof (value as Problem).status === "number" &&
    typeof (value as Problem).detail === "string"
  );
}

/** The problem in an error body, or a generic one for a response that is not a problem. */
function toProblem(error: unknown, response: Response | undefined): Problem {
  if (isProblem(error)) return error;
  const status = response?.status ?? 0;
  return {
    type: "about:blank",
    title: status ? `HTTP ${status}` : "Network error",
    status,
    code: status ? "unexpected_response" : "network_error",
    detail: status
      ? "The API returned an unexpected response."
      : `The API at ${API_BASE_URL} could not be reached. Is the backend running?`,
  };
}

type Result<T> = { data?: T; error?: unknown; response: Response };

/** The data of a successful call; an `ApiError` otherwise (including network failures). */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  let result: Result<T>;
  try {
    result = await call;
  } catch {
    throw new ApiError(toProblem(undefined, undefined));
  }
  if (result.error !== undefined || !result.response.ok) {
    throw new ApiError(toProblem(result.error, result.response));
  }
  return result.data as T;
}

/** The absolute URL of a path the API returned, such as a document's `file_url`. */
export function apiUrl(path: string): string {
  return new URL(path, API_BASE_URL).toString();
}
