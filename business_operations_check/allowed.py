# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The SAP writes a proposal may make: service -> entity or function -> rule.

The kit's shape (`sap_kit/proposal.py`, outside): `ops`, the `key` fields that name the record
and the `fields` a write may change. The agent's ApprovalHook refuses a write call outside it
before anything is stored, and the approvals API refuses to approve one; the stack passes it
to both as APPROVALS_ALLOWED. Only the named function imports the shipped packs call: the
model is given no generic entity create or update.

A pack that adds a write needs its rule here first; a test checks every function import the
shipped packs declare is listed.
"""

ALLOWED = {
    "API_SUPPLIERINVOICE_PROCESS_SRV": {
        "Release": {
            "ops": ["function_import"],
            "key": [],
            "fields": ["SupplierInvoice", "FiscalYear", "DiscountDaysHaveToBeShifted"],
        },
        "Post": {
            "ops": ["function_import"],
            "key": [],
            "fields": ["SupplierInvoice", "FiscalYear"],
        },
        "Cancel": {
            "ops": ["function_import"],
            "key": [],
            "fields": [
                "SupplierInvoice",
                "FiscalYear",
                "PostingDate",
                "ReversalReason",
            ],
        },
    }
}
