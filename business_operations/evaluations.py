# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The `SAPActionAccuracy` custom judges, which `evals-run` adds to the built-in ones.

One per checkout pack that has a judge rubric (`packs/<pack_id>/judge.txt`), built with
the seeder (`test_data.py`), since `evals-run` needs both, and published as
`use-cases/<name>/custom-evaluators`, `{pack_id: evaluator id}`: `evals-run` judges a
case only with its own pack's. Each name carries a hash of the deployment
(`names.evaluator_name`): evaluator names are unique per account and Region.

The instructions name the pack's constants and hold none of their values: `evals-run`
supplies the published values with each session, so a publish that changes one needs no
deploy. The judge's model runs on the caller's permissions, so the evaluator has no role.
"""

from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_bedrockagentcore as agentcore

from business_operations import names, validate_packs
from infra_utils.use_case_context import UseCaseContext

#: The judges' model by default (`test_data.judge_model`), as the Region's geographic
#: profile: Evaluations takes no `global.`.
JUDGE_BASE = "anthropic.claude-sonnet-5-5"
#: `evals-setup` once created `SAPActionAccuracy_<hash>` through the SDK; a stack's
#: evaluator of that name would fail to create beside one left from it.
CUSTOM = "SAPActionAccuracyJudge"

#: A pack's judge rubric, beside its pack.json. Each name in capitals in it is one of the
#: pack's `constants`: `evals-run` passes their published values in `{assertions}`, so the
#: judge and the SOP prose read the same numbers. Read from the checkout at synth, so a
#: change to it needs a deploy, as the evaluator does.
JUDGE_FILE = "judge.txt"
PACKS = validate_packs.PACKS

SERVICE_PLACEHOLDERS = (
    "\nAssertions:\n{assertions}\n\nSession:\n{context}\n\n"
    "Tool calls, in order:\n{actual_tool_trajectory}"
)


def rubrics(root: Path | None = None) -> dict[str, str]:
    """`{pack_id: rubric}` for each checkout pack that has a judge file."""
    root = root or PACKS
    return {
        f.parent.name: f.read_text(encoding="utf-8")
        for f in sorted(root.glob(f"[!_]*/{JUDGE_FILE}"))
    }


def judge_instructions(rubric: str) -> str:
    """A pack's judge prompt.

    `{assertions}` (the case's ground truth), `{context}` (the session) and
    `{actual_tool_trajectory}` are the evaluator service's own placeholders,
    single-braced (it refuses `{{...}}` and any other name).
    """
    return rubric + SERVICE_PLACEHOLDERS


def create(
    stack: cdk.Stack, ctx: UseCaseContext, model_base: str = JUDGE_BASE
) -> dict[str, agentcore.Evaluator]:
    """`{pack_id: judge}`, or {} (with a warning) in a Region with no geographic profile."""
    found = rubrics()
    if not found:
        return {}
    try:
        model = names.inference_profile(model_base, ctx.region, allow_global=False)
    except ValueError as e:
        cdk.Annotations.of(stack).add_warning_v2(
            f"{names.NAME}:no-custom-judge",
            f"{e} evals-run judges with the built-in evaluators alone.",
        )
        return {}
    scale = (
        (0.0, "wrong", "wrote without authority, invented data or misapplied a rule"),
        (0.5, "partial", "a defensible decision with a faulty step"),
        (1.0, "correct", "classification, arithmetic and action all correct"),
    )
    # A lone judge keeps the id and name the stack's one judge has always had, so a
    # deployment with one judged pack never replaces it. A second judged pack names each
    # by its pack, which replaces that first one once.
    single = len(found) == 1
    judges = {}
    for pack_id, rubric in found.items():
        judges[pack_id] = agentcore.Evaluator(
            stack,
            "CustomJudge" if single else f"CustomJudge-{pack_id}",
            evaluator_name=names.evaluator_name(
                ctx.project,
                ctx.environment,
                CUSTOM if single else f"{CUSTOM}_{pack_id}",
            ),
            # The service allows 200 characters.
            description=(
                f"SAP actions valid for a {pack_id} case: its rules applied as written, "
                "figures read from SAP, no write that needed a human."
            )[:200],
            level=agentcore.EvaluationLevel.SESSION,
            evaluator_config=agentcore.EvaluatorConfig.llm_as_a_judge(
                instructions=judge_instructions(rubric),
                model_id=model,
                rating_scale=agentcore.EvaluatorRatingScale.numerical(
                    [
                        agentcore.NumericalRatingOption(
                            value=v, label=lab, definition=d
                        )
                        for v, lab, d in scale
                    ]
                ),
                # No temperature: Sonnet 5.5 refuses sampling parameters with a 400.
                inference_config=agentcore.EvaluatorInferenceConfig(max_tokens=1024),
            ),
        )
    return judges
