# HelloScan CRM matching core (Python reference implementation)

This package implements conservative company matching and explicit-consent rules for the Step 6 CRM workflow. It is a local reference/test implementation, not a cloud service and not yet embedded in the Android APK.

## Safety rules

- The numeric score is a deterministic similarity score, **not a calibrated probability**.
- An exact match requires either an exact TIN plus a compatible company name, or an exact normalized legal name plus exact website domain.
- Conflicting TINs or domains block an exact match.
- Multiple records satisfying the exact gate are treated as ambiguous.
- The closest candidate is returned even when no exact match exists.
- Matching never writes to the database.
- A write intent is returned only after explicit user confirmation.
- Existing-client writes require both a selected client and selected inquiry.

## Step 6 mapping

Build candidate records from crm_clients joined with available crm_permanent_info and/or crm_preliminary_info. crm_clients provides id and legal_name; website and TIN are stored in company-information records. Inquiry choices come from crm_inquiries for the selected client_id.

A confirmed existing contact maps to crm_inquiry_contacts: inquiry_id, salutation, first_name, last_name, country_code_id, contact_number, and contact_email.

A new-client flow must prepare crm_clients, crm_inquiries, and the appropriate preliminary/permanent company-information record. A production adapter must validate required fields and foreign keys before inserts.

## Run tests

From this directory:

    python -m unittest -v

The Flutter app remains the Android capture/OCR application. This Python package is the first executable reference for matching and consent logic; the same behavior must be ported into the on-device Dart app before it can run offline inside the APK.
