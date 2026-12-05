---
name: 50deeds-signed-deed-efile
description: Pick up signed deed packages clients upload to 50deeds.com, save them to the case's Drive folder, check signatures and notary, split deed and recording forms into efile, look up the eRecording vendor, and email order@50deeds.com. Use for the scheduled signed-deed intake, or when staff ask to process a signed upload or prepare an order for efiling.
version: 1.0.0
platforms: [linux]
metadata:
  owner: 50deeds
  managed_by: leadersgroup/50deeds-agents (overwritten on every deploy; do not edit in place)
---

# 50deeds signed-deed intake

One run handles every order with a new signed upload. The run prepares the
files and tells ops what to do. It never sends anything to a county and never
contacts a client.

Scripts (run with `python3`, all print JSON):
`SK=$HERMES_HOME/skills/50deeds/signed-deed-efile/scripts`
- `$SK/gdrive.py`: find the case folder, check/create `signed` and `efile`, upload
- `$SK/pdf_tools.py`: fetch the upload, thumbnail sheet, page images, split
- `$SK/send_report.py`: the one report email, from admin@50deeds.com to order@50deeds.com

Work in a fresh scratch folder per run: `W=$HERMES_HOME/cache/intake/$(date +%Y%m%d-%H%M)`.
Delete it at the end of the run (client PII; keep the volume small).

## Tools

The three internal apps are MCP servers in this profile, read-only by tool
filter. Never try to change records in them.
- **fiftydeeds** (50deeds.com): `query_order`, `invoke_get_attachment_download_url`, `invoke_get_attachment_content`
- **deedcraft**: `query_countydeedefileinfo`
- **recnotes** (Recording Notes): `query_county`

If an MCP server is missing or not signed in, stop the run and send the report
with that one line ("fiftydeeds MCP not connected"), so ops knows the run did nothing.

## 1. Find new client uploads

`query_order` for status exactly `Awaiting Signature`, sorted `-updated_date`.
Fields: `id`, `custom_order_id`, `property_address`, `county`, `state`,
`client_email`, `order_scope`, `status`, `attachments`.

An attachment is a **new client upload** when all hold:
- `uploaded_by` is not `admin@50deeds.com` or another `@50deeds.com` / `@leaderslawfirm.com` address (usually it equals `client_email`);
- `uploaded_at` is set;
- the case's Drive `signed` folder has no file created at or after `uploaded_at`:
  `python3 $SK/gdrive.py signed-status <case_folder_id> --since <uploaded_at>` and look at `newer_than_since`.
  Don't compare names; staff rename files. This is what stops a re-run from processing a file twice.

No new uploads: end quietly. **No email.**

## 2. Save the upload to Drive

1. `python3 $SK/gdrive.py find-case <custom_order_id>` (it falls back to the
   last six digits). No folder: skip the order, list it in the report as "no Drive folder".
2. Fetch the file:
   - Preferred: `invoke_get_attachment_download_url` (orderId = the record's `id`, not `custom_order_id`; plus the attachment's `file_uri`), then
     `python3 $SK/pdf_tools.py fetch "<url>" $W/<order>/upload.pdf --size <size>`.
   - Fallback: `invoke_get_attachment_content`; save the tool result JSON to a file and run `pdf_tools.py fetch <that.json> ...`. Never read base64 into the conversation.
   - Over 10 MB, size mismatch, not a PDF, or any error: stop for this order, report "upload found, could not fetch file" with file name and upload time.
3. `python3 $SK/gdrive.py ensure-folders <case_folder_id>`, then upload the
   untouched original to `signed` under the `next_name` from `signed-status`
   (`signed.pdf`, then `signed 2.pdf`, ...):
   `python3 $SK/gdrive.py upload <signed_id> $W/<order>/upload.pdf --name "signed.pdf"`.

Layout:
```
<orderID> - <address>/
  signed/
    signed.pdf          the client's upload, untouched
    efile/
      deed.pdf          signed deed pages only
      <form>.pdf        one file per recording form, short name
```

## 3. Check it is signed, then split

Uploads are usually copier scans with no text layer.
1. `python3 $SK/pdf_tools.py sheet <upload.pdf> $W/<order>/sheet.png` and use vision on that sheet to classify every page.
2. `python3 $SK/pdf_tools.py pages <upload.pdf> $W/<order>/pg --dpi 110 --pages <signature and notary pages>` and use vision on those images. Only use image paths the script printed.

Page classes:
- **Cover / internal (never efiled):** Section I cover, Section II execution instructions (usually 2 pages), Certificate of Authenticity, Section III disclaimer, notes page, ID copies such as a driver's license.
- **Deed:** first deed page (return-to / recording-requested-by block, deed title) through the notary acknowledgment and any exhibit (legal description).
- **Recording forms:** state/county forms that record with the deed: CA PCOR, PA REV-183, VA CC-1570, NJ RTF-1, AL RT-1, NV Declaration of Value, GA PT-61, MI L-4260, coal notice pages, certificate of trust where the county records it. The returned package normally contains them; look there before calling anything missing.

Typical: Prepare & Record, 9 pages = p1-5 internal, p6-7 deed + acknowledgment, p8-9 PCOR. Michigan, 8 pages = p1-5 internal, p6-7 deed + acknowledgment, p8 L-4260. Always classify yourself.

The deed is ready only if, on the rendered pages:
- every grantor signature line is signed;
- the notary acknowledgment is complete, seal/stamp visible, date filled in;
- the deed portion has the same page count as the unsigned signing package in the case's QCD / `signing pkg` folder.

Any failure (unsigned line, no seal, missing page, illegible, not a deed package): don't split or efile; report what failed and on which page.

If ready:
1. `python3 $SK/pdf_tools.py split <upload.pdf> $W/<order>/deed.pdf <deed pages>`
2. One file per form, e.g. `... split <upload.pdf> "$W/<order>/PCOR.pdf" 8-9`. Short names: `PCOR.pdf`, `REV-183.pdf`, `transfer aff.pdf`.
3. Upload each to `efile` with `gdrive.py upload <efile_id> <file>`.

## 4. Find the eFile vendor

`query_countydeedefileinfo` with `{"name": "<County>", "state": "<ST>"}`, county
exactly as stored ("Sacramento County"; CT and RI by town: "Town of ..." / "City of ...").
Recommended vendor = field `col_9`: `EPN`, `CSC`, `Simplifile` or `Paper File`.
Per-vendor yes/no: `EPN efile`, `CSC efile`, `Simplifile efile`.
Also read `query_county` (Recording Notes) for that county and follow its notes.

- **Paper File:** the scan can't be recorded; the client must mail the signed
  original. Still finish steps 2-3. Flag **PAPER FILE – NEED SIGNED ORIGINAL**
  in the report. Known: El Paso County, TX (paper only, whatever older notes say).
- **No row:** say so; ask ops to confirm whether the county is paper file. Never edit a row; if a row looks wrong, say why.
- **EPN, CSC, Simplifile:** step 5.

## 5. eRecording vendor

This agent has no vendor access yet (API access has been requested from ePN,
CSC and Simplifile). Until a vendor section is added to this skill:
- Do not open vendor websites and do not sign in anywhere.
- Report the order as **ready to stage on <vendor>**, with the efile file names,
  the document type the deed needs, and the indexing data read from the deed:
  grantor(s), grantee(s), APN, consideration, transfer tax as stated.
- Note any fee point ops must answer from the documents, without claiming an
  exemption the documents contradict (e.g. CA SB2 fee when the PCOR says not a principal residence).
- If the order's `status` has already moved past `Awaiting Signature` (e.g. `Recording`), say so: staff may already be filing it.

Ops stages and sends the package. Never submit anything to a county.

## 6. Report email

One email per run, only if at least one order was found:
write the HTML to `$W/report.html`, then
`python3 $SK/send_report.py --subject "<subject>" --html-file $W/report.html`.
The script only sends to order@50deeds.com from admin@50deeds.com. If it
fails, put the error in your final answer (cron output) and stop; don't retry more than once.

Subject: `Signed deed received – <orderID> – <address>` (one order) or
`Signed deeds received – N orders`. If any order is paper file, append
` – PAPER FILE: original needed`.

Per order, plain and short:
- order ID, address, county/state, client email, file name, upload time;
- Drive links: case folder, `signed` file, `efile` files;
- signature check: ready, or what failed and on which page;
- vendor (DeedCraft) and status: "ready to stage on CSC" with indexing data, or why it stopped (paper file, no row, fetch failed, no Drive folder);
- paper file, as the first line of that order's block: "PAPER FILE – NEED SIGNED ORIGINAL. <County>, <ST> records on paper only, so the uploaded scan can't be recorded. Please email the client (<client_email>) to mail the signed original package to 50deeds.com, 6075 Barfield Road, Sandy Springs, GA 30328, by a trackable carrier (USPS Priority, FedEx or UPS)." Include the signature result;
- flags for review (conflicting exemption, suspect DeedCraft row).

## 7. Finish

Delete `$W`. Final answer (the cron output): one line per order with its
result, or "No new signed uploads."

## Never

- Submit or send anything to a county or vendor; contact a client; email anyone but order@50deeds.com.
- Write to the 50deeds.com, DeedCraft or Recording Notes apps.
- Overwrite, rename, move or delete Drive files (`gdrive.py` can't).
- Install packages or create virtualenvs; everything needed is preinstalled.
- Keep client documents after the run.
