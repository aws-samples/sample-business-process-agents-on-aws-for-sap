// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: Apache-2.0
// GENERATED from use-cases/business-operations/types/pack-spec.schema.json. Do not edit:
// change the schema, then run `deploy.sh usecase run business-operations types`.

/**
 * What a new pack is, in the analyst's words, never pack keys. The server composes `gateway_tools`
 * (the read set, and only the read set), `model_tier`, `process_type_to_sop`, `source` and `fields`
 * itself, so no field here widens what the agent can reach. A key this does not declare is refused
 * rather than ignored, so a submitter who tried to set `gateway_tools` is told it is not theirs to
 * set.
 */
export interface PackSpec {
  /**
   * What an operator sees, e.g. `Field Service Parts`.
   */
  display_name: string
  /**
   * One or two sentences on what this pack is for.
   */
  description: string
  /**
   * 2 to 8 characters, lowercase letters and digits, starting with a letter. The prefix of every
   * case id this pack mints, so no two packs may claim the same one: a collision is a 400 naming
   * the pack that holds it.
   */
  short_id: string
  kind: CreateKind
  /**
   * What makes a record an exception, in business language. The composed prompt is written around
   * it and it becomes the text of the `source` marker the survey resolves, so it does the most work
   * of any field here.
   */
  definition: string
  /**
   * One name per situation this pack handles. Each is mapped to `<pack_id>/<process_type>.txt`, so
   * write an SOP per name with `PUT /packs/{pack_id}/sops/{process_type}`. Required, because
   * `process_type_to_sop` is privileged: a pack created without one could never be given one over
   * HTTP.
   */
  process_types: string[]
  /**
   * What each case carries, and how it renders. Worth filling in now: `fields` and `field_map` are
   * privileged, so an attribute left out here is a checkout change later. Each SAP path is written
   * as a marker for the survey to resolve, and an empty list composes cases with no attributes.
   */
  attributes?: PackAttributeSpec[]
  /**
   * The pack's thresholds, by symbol, e.g. `{"MIN_STOCK_PCT": 20}`, checked against the ranges
   * every write path enforces.
   */
  constants?: { [key: string]: number }
  /**
   * How old a record must be to become a case. Required for `kind: aging` and refused for any other
   * kind.
   */
  older_than_days?: number
}

/**
 * How the exception is found: `filter` matches a condition on a record, `absence` a record missing
 * an expected counterpart, `aging` one older than `older_than_days`. These are the kinds the poller
 * can execute; `event`, `comparison` and `derived` are authored from a checkout.
 */
export enum CreateKind {
  Filter = "filter",
  Absence = "absence",
  Aging = "aging",
}

/**
 * What a renderer can do with the value.
 */
export enum AttributeType {
  String = "string",
  Date = "date",
  Amount = "amount",
  Decimal = "decimal",
}

/**
 * One attribute a created pack carries. Its SAP path is written as a survey marker.
 */
export interface PackAttributeSpec {
  /**
   * May not shadow a property of every case record: the attribute is written into the case's open
   * `attributes` map, so the platform's own column of that name is what a reader would lose.
   */
  name: string
  /**
   * The column heading, and the name the agent is shown.
   */
  label: string
  type: AttributeType
  /**
   * Required for `amount` and read for nothing else. Must name another attribute this spec
   * declares: a figure without its currency is a bare number.
   */
  currency_field?: string
  /**
   * false hides the field from the case detail panel while leaving it available to the agent.
   */
  panel?: boolean
}

export const PACK_SPEC_NAME_PATTERN = "^[a-z][a-z0-9_]*$" as const
export const PACK_SPEC_MAX_TEXT = 2000 as const
export const PACK_SPEC_CONSTANT_PATTERN = "^[A-Z][A-Z0-9_]*$" as const
