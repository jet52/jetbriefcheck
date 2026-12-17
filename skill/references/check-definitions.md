# Brief Compliance Check Definitions

All citations verified against the ND Rules of Appellate Procedure and ND Rules of Court.

## Mechanical Checks (Deterministic)

These are run by `check_brief.py` — no changes needed here.

| ID | Check | Rule | Failed Severity |
|---|---|---|---|
| FMT-001 | Paper size 8.5 x 11" | 32(a)(4) | REJECT |
| FMT-002 | Left margin >= 1.5" | 32(a)(4) | REJECT |
| FMT-003 | Right margin >= 1" | 32(a)(4) | CORRECTION |
| FMT-004 | Top margin >= 1" | 32(a)(4) | CORRECTION |
| FMT-005 | Bottom margin >= 1" (excluding page numbers) | 32(a)(4) | CORRECTION |
| FMT-006 | Font size >= 12pt | 32(a)(5) | REJECT | ⚠ High false-positive rate — flags small fonts in page numbers, headers, superscripts |
| FMT-007 | Max 16 chars/inch | 32(a)(5) | CORRECTION |
| FMT-008 | Plain roman style | 32(a)(6) | NOTE |
| FMT-009 | Double-spaced body text | 32(a)(5) | CORRECTION | ⚠ High false-positive rate — spacing detection miscalibrated for many PDF encodings |
| FMT-011 | Pages numbered at bottom | 32(a)(4) | CORRECTION |
| FMT-012 | Numbering starts with "1" on cover | 32(a)(4) | NOTE |
| PG-001 | Principal brief <= 38 pages (excl. addendum) | 32(a)(8) | REJECT |
| PG-002 | Reply brief <= 12 pages | 32(a)(8) | REJECT |
| PG-003 | Amicus brief <= 19 pages | 29(a)(5) | REJECT |
| PG-004 | Amicus rehearing brief <= 10 pages | 29(b)(4) | REJECT |
| PG-005 | Petition for rehearing <= 10 pages (excl. addendum) | 40(b) | REJECT |
| COV-001 | Cover color matches brief type | 32(a)(2) | CORRECTION |
| COV-002 | "ORAL ARGUMENT REQUESTED" on cover | 28(h)/34(a)(1)(C) | NOTE |
| CNT-004 | Paragraphs numbered (arabic numerals) | 32(a)(7) | CORRECTION |
| SEC-013 | Certificate of Compliance present | 32(d) | CORRECTION |
| REC-001 | Record citations present (R#:#) format | 30(a) | NOTE |
| CIT-001 | ND case citations: medium-neutral format | N.D.R.Ct. 11.6(b) | CORRECTION |

## Semantic Checks (Claude Code Evaluation)

These checks are evaluated by Claude Code during the skill workflow. For each check, read the brief's `full_text` and evaluate against the criteria below.

### Applicability by Brief Type

Before evaluating, filter checks by brief type:
- **All types**: SEC-001 through SEC-004, CNT-001, CNT-002, CNT-003, PRV-001, PRV-002 through PRV-006, WRT-001 through WRT-003, CIT-002
- **Appellant only**: SEC-005, SEC-006, SEC-007, SEC-008, SEC-010, SEC-011
- **Appellant + Appellee + Amicus**: SEC-009
- **Appellant + Appellee**: SEC-012
- **Appellant + Appellee + Cross-appeal**: REC-002, REC-003
- **Amicus only**: SEC-014, SEC-015
- **Party briefs (Appellant, Appellee, Reply, Cross-appeal, Petition for Rehearing)**: CNT-005

Note: PRV-002–006, WRT-001–003, and CIT-002 are applicable to all brief types but auto-pass when the case type or document type doesn't trigger them (e.g., WRT checks auto-pass if the document is not a writ petition).

If a check does not reach this brief, distinguish two cases:

- **Brief type known, check does not apply** — `"passed": true, "applicable": false`, message "Not applicable to {brief_type} briefs."
- **Brief type is `unknown`** — `"passed": false, "applicable": false`, message "Not determined — brief type could not be identified, so this type-specific check was not run." Sixteen checks are gated on brief type, six of them at REJECT severity (SEC-006, SEC-008, SEC-009, SEC-014, RHR-001, RHR-003); calling them "not applicable" would tell the reader they were correctly excluded when they were never run.

### Evaluation Guidance

For each applicable check, evaluate as follows. Cross-reference the rule text in `~/cDocs/refs/rules/ndrappp/` for exact rule language.

#### SEC-001 — Table of Contents Present
**Rule**: 28(b)(1) — "a table of contents, with paragraph references"
**Look for**: A section labeled "Table of Contents", "Contents", or similar near the beginning of the brief (typically after the cover page). The TOC should list the major sections/headings of the brief.
**Pass if**: A TOC section exists with section headings listed.
**Fail if**: No TOC is present at all.
**Severity**: REJECT

#### SEC-002 — TOC Uses Paragraph References
**Rule**: 28(b)(1) — requires "paragraph references"
**Look for**: Whether the TOC references use paragraph numbers (¶, ¶¶, [1], [2], etc.) as opposed to only page numbers. Under ND practice, briefs use paragraph numbering per Rule 32(a)(7), and the TOC should reference those paragraph numbers.
**Pass if**: TOC entries include paragraph references (¶ symbols or bracketed numbers pointing to paragraph numbers in the body).
**Fail if**: TOC entries use only page numbers with no paragraph references.
**Note**: Many briefs use page numbers in the TOC — this is a common deficiency. If the TOC uses page numbers exclusively, fail this check.
**Severity**: CORRECTION

#### SEC-003 — Table of Authorities Present
**Rule**: 28(b)(2) — "a table of authorities—cases (alphabetically arranged), statutes, and other authorities—with references to the paragraphs in the brief"
**Look for**: A section listing cases, statutes, and other authorities cited in the brief, typically after the TOC.
**Pass if**: A TOA section exists listing authorities.
**Fail if**: No TOA section is found.
**Severity**: REJECT

#### SEC-004 — TOA: Cases Alphabetical, Paragraph Refs
**Rule**: 28(b)(2)
**Look for**: (1) Cases listed in alphabetical order. (2) References use paragraph numbers rather than only page numbers.
**Pass if**: Cases appear alphabetical and references include paragraph numbers.
**Fail if**: Cases are not alphabetical, or references use only page numbers.
**Severity**: CORRECTION

#### SEC-005 — Jurisdictional Statement
**Rule**: 28(b)(3) — applies only to original jurisdiction applications
**Look for**: A statement of jurisdiction or basis for appellate jurisdiction. However, Rule 28(b)(3) specifically applies to "original proceedings" (original jurisdiction applications), not standard appeals.
**Pass if**: This is a standard appeal (not an original jurisdiction proceeding) — passes automatically. OR, if an original proceeding, a jurisdictional statement is present.
**Fail if**: This is an original jurisdiction proceeding and no jurisdictional statement is provided.
**Note**: Most appellate briefs are standard appeals, so this typically passes automatically. Only fail if the cover page or text clearly indicates an original proceeding (e.g., "Application for Supervisory Writ") AND no jurisdictional statement is found.
**Severity**: CORRECTION

#### SEC-006 — Statement of Issues
**Rule**: 28(b)(4) — "a statement of the issues presented for review"
**Look for**: A section titled "Statement of Issues", "Issues Presented", "Issues", or similar, listing the legal questions the court is asked to decide.
**Pass if**: An issues section exists with identifiable legal questions.
**Fail if**: No issues section is found.
**Severity**: REJECT

#### SEC-007 — Statement of the Case
**Rule**: 28(b)(5) — "a statement of the case briefly indicating the nature of the case, the course of the proceedings, and the disposition below"
**Look for**: A section describing the procedural history — the nature of the case, what happened in the lower court, and the disposition being appealed.
**Pass if**: A procedural history / statement of the case section exists.
**Fail if**: No such section is found. Note: sometimes combined with Statement of Facts — if procedural history is addressed there, it passes.
**Severity**: CORRECTION

#### SEC-008 — Statement of Facts with Record References
**Rule**: 28(b)(6) — "a statement of the facts relevant to the issues...with appropriate references to the record (see Rule 28(f))"
**Look for**: (1) A Statement of Facts section. (2) References to the record — look for citations like "App. 15", "Doc. 23", "(R. 45)", "Tr. 112", appendix references, or similar record citations.
**Pass if**: Facts section exists AND contains record references.
**Fail if**: No facts section, OR facts section lacks record references.
**Severity**: REJECT

#### SEC-009 — Argument Section Present
**Rule**: 28(b)(7) — "the argument"
**Look for**: A substantive section labeled "Argument" containing legal analysis with citations to authority.
**Pass if**: An argument section with legal analysis is present.
**Fail if**: No argument section found.
**Severity**: REJECT

#### SEC-010 — Standard of Review Stated
**Rule**: 28(b)(7)(B)(i) — "a concise statement of the applicable standard of review"
**Look for**: Either a standalone "Standard of Review" section or standard-of-review language within the argument (e.g., "de novo", "clearly erroneous", "abuse of discretion", "reasonable doubt").
**Pass if**: Standard of review is stated (either as a section or within the argument for each issue).
**Fail if**: No standard of review language found anywhere in the argument.
**Severity**: CORRECTION

#### SEC-011 — Preservation Citations
**Rule**: 28(b)(7)(B)(ii) — "citation to the record showing that the issue was preserved for review; or a statement of grounds for seeking review of an issue not preserved"
**Look for**: In the argument section, citations showing where each issue was raised below (e.g., "preserved at Tr. 45", "raised in motion at Doc. 12"), or a statement that the issue is raised for the first time on appeal with grounds for review (e.g., obvious error).
**Pass if**: The argument includes preservation citations or addresses preservation.
**Fail if**: No preservation language is found. However, be lenient — if the argument cites to the record in the course of arguing each issue, that may suffice.
**Severity**: NOTE

#### SEC-012 — Conclusion with Precise Relief
**Rule**: 28(b)(7)(D) — "a short conclusion stating the precise relief sought"
**Look for**: A "Conclusion" section that states what the party wants the court to do (e.g., "reverse and remand", "affirm the judgment", "reverse with instructions to dismiss").
**Pass if**: Conclusion exists and states specific relief sought.
**Fail if**: No conclusion, or conclusion is vague (e.g., "For the above reasons, the Court should rule in Appellant's favor" without specifying the relief).
**Severity**: CORRECTION

#### SEC-014 — Amicus: Identity/Interest Statement
**Rule**: 29(a)(4)(C) — "a concise statement of the identity of the amicus curiae, and its interest in the case"
**Look for**: A section identifying who the amicus is and why they have an interest in the case.
**Pass if**: Identity and interest statement is present.
**Fail if**: Missing.
**Severity**: REJECT

#### SEC-015 — Amicus: Disclosure Statement
**Rule**: 29(a)(4)(D) — disclosure of authorship and funding
**Look for**: A statement disclosing whether a party or party's counsel authored the brief and whether anyone other than the amicus or its counsel made a monetary contribution to the preparation or submission of the brief.
**Pass if**: Disclosure statement present.
**Fail if**: Missing.
**Severity**: CORRECTION

#### CNT-001 — Party References Use Actual Names
**Rule**: 28(e) — "Except as required under Rule 14, counsel should use the parties' actual names or the designations used in the lower court or agency proceeding, or such descriptive terms as 'the employee,' 'the injured person,' 'the taxpayer,' 'the purchaser.'"
**Look for**: How the brief refers to each party, judged party by party; do not pool the references to different parties. Count references in the body only (facts through conclusion), leaving out the cover, signature block, certificates, and the sentence that first identifies a party. A party referred to fewer than 5 times in the body is not assessed. Compliant references: actual names (e.g., "Smith", "Kawasaki"); lower-court designations (Plaintiff/Defendant, Petitioner/Respondent); descriptive terms ("the State", "the City", "the employer", "the mother"); and initials or other designations required under Rule 14. Non-compliant references: the appellate labels "Appellant", "Appellee", "Cross-Appellant", "Cross-Appellee", alone or with "the".
**Pass if**: For every assessed party, most references are compliant. Occasional use of an appellate label for clarity is acceptable.
**Fail if**: Any assessed party is referred to mostly by an appellate label. Name the party and give the approximate counts (e.g., "the appellee: 'Appellee' 16 times, her name 3 times").
**Note**: Judging party by party matters: frequent use of one party's name does not excuse referring to the other party only as "the Appellee". Rule 28(e) uses "should", so this check is advisory and never drives the recommendation by itself.
**Severity**: NOTE

#### CNT-002 — Brief Is Concise, No Irrelevant Matter
**Rule**: 28(l) — "must be concise...free from burdensome, irrelevant or immaterial matters"
**Look for**: Whether the brief contains obviously irrelevant, scandalous, or excessively repetitive material.
**Pass if**: The brief appears focused and relevant. Most briefs pass this check.
**Fail if**: The brief contains clearly irrelevant, scandalous, or grossly repetitive material.
**Note**: Apply a generous standard — only fail for egregious cases.
**Severity**: NOTE

#### CNT-003 — Statutes/Rules in Brief or Addendum
**Rule**: 28(g) — "the relevant parts must be set out in the brief or in an addendum"
**Look for**: If the brief discusses statutes, rules, or regulations, whether the relevant text is included in the brief body or in an addendum.
**Pass if**: Relevant statutes/rules are quoted or an addendum contains them, OR the brief does not involve statutory interpretation requiring the text.
**Fail if**: The brief argues about specific statutory/regulatory language that is neither quoted in the brief nor included in an addendum.
**Severity**: NOTE

#### PRV-001 — Privacy: Minor Names Redacted
**Rule**: N.D.R.Ct. 3.4(b)(1)(C) — "the name of an individual known to be a minor" must be redacted to "the minor's initials"
**Cross-reference**: Rule 14(a)(5) also requires minor children to be referred to by initials. PRV-001 covers this obligation under both rules.
**Look for**: Whether the brief uses the full first or last name of any individual known to be a minor. Minors should be identified only by initials (e.g., "H.R.", "A.R.") throughout the brief. Check for inconsistent usage where initials are used in some places but full names appear elsewhere.
**Pass if**: All minors are consistently referred to by initials only. Using initials with periods (e.g., "H.R.") or without (e.g., "HR") is acceptable. A placeholder pseudonym that is plainly not a real name ("John Doe", "Jane Doe", "Child 1", "the minor child") also complies: it reveals no identity. Do not fail it as a full name.
**Fail if**: A minor's full first name, last name, or both appear anywhere in the brief text (excluding the cover page party caption, where the parent's name naturally appears). Common indicators: the brief uses initials for a minor in most places but slips into using the actual name in others.
**Note**: Rule 3.4(b)(3)(E) exempts minors who are parties in certain case types (traffic, name change, conservatorship, protection orders). In a standard custody/family law appeal, the children are not parties and the exemption does not apply — initials are required. Be alert to first names appearing in quoted testimony or narrative that inadvertently reveal a minor's identity when initials are used elsewhere.
**Severity**: CORRECTION

#### CNT-005 — No Incorporation by Reference
**Rule**: 28(f)(2) — "A party may not incorporate by reference the contents of a brief filed elsewhere or in another case." (effective September 1, 2026)
**Look for**: Language adopting or incorporating arguments from a district court brief, a summary judgment memorandum, a brief in another appeal or case, or another filing below — e.g., "incorporated herein by reference", "adopts the arguments made in its brief to the district court", "for the reasons stated in its summary judgment brief (R45)".
**Pass if**: The brief makes its arguments itself. The following are not incorporation under (f)(2): joining in or adopting part of another party's appellate brief in this case (Rule 28(j)); an appellant's reply or cross-appeal answer referring to its own principal brief in this appeal (Rule 28(i)(2)); citing a filing below as record evidence of what was argued there, e.g., to show preservation.
**Fail if**: The brief incorporates by reference the contents of a brief filed in the district court, in another court, or in another case, in place of argument.
**Note**: Applies to party briefs only; an amicus is not a party. The Explanatory Note's example: "a party may not incorporate by reference an argument made in a summary judgment brief filed in district court."
**Severity**: CORRECTION

#### REC-002 — Record Citation Format
**Rule**: 30(b)(1) — record citations must use the format (R{index}:{page}), e.g. (R156:12); where more than one district court record is cited, the full case number on first reference to each case (54-2020-CV-00012 R19:2), then the case type designator and last four digits (CV-0012 R19:2); "Id." may not be used for record or exhibit citations. Recordings are cited with HH:MM:SS time codes (30(b)(2)), and page numbers are the PDF viewer's sequential page numbers (30(b)(3)).
**Applies to**: Appellant, appellee, and cross-appeal briefs. For these types, always evaluate this check; never mark it not applicable.
**Look for**: Every place the brief relies on evidence or other record material (testimony, exhibits, orders, filings, transcripts), and how each reference is cited. Note references in other formats (e.g., "App. 15", "Doc. 23", "Tr. 45", bare page numbers), any "Id." used in place of a record citation, and record material described with no citation at all.
**Pass if**: Record references consistently use the (R#:#) format or a close variant (e.g., [R156:12]); or the brief refers to no record material at all, in which case say so in the message.
**Fail if**: Most of the brief's record references use non-compliant formats or carry no citation. That includes a brief that discusses evidence, testimony, or proceedings below but contains no record citations: Rule 30(a) requires a citation for each such reference, and 30(b)(1) prescribes its form.
**Note**: If the brief uses a mix of formats, note which are non-compliant. REC-001 (mechanical) reports only whether any (R#:#) citation appears; this check judges whether the record references the brief actually makes are cited correctly, so both can fail on the same brief.
**Severity**: CORRECTION

#### REC-003 — Record Citations Identify Items
**Rule**: 30(a) — record references must include "information identifying the item, for example 'Statement of John Doe'"
**Applies to**: Appellant, appellee, and cross-appeal briefs. For these types, always evaluate this check; never mark it not applicable.
**Look for**: Whether the record citations the brief does make provide enough context to identify what is being cited, either in the surrounding text or in the citation itself.
**Pass if**: Record citations are generally accompanied by identifying context (e.g., "Dr. Smith's deposition (R45:12)", "the district court's order (R102:1)"); or the brief contains no record citations. In that case, say "No record citations to evaluate; their absence is assessed under REC-002." Do not fail this check for the absence.
**Fail if**: Many citations are bare references like (R12:5) with no surrounding context about what the item is.
**Note**: Be somewhat lenient — if the context is clear from the surrounding sentence, the citation need not repeat the identification.
**Severity**: NOTE

#### PRV-002 — Identity Protection: Mental Health Respondent
**Rule**: 14(a)(1) — respondent in a mental health proceeding must be referred to by initials only
**Look for**: First determine if this is a mental health case (indicators: "mental health commitment", "treatment order", N.D.C.C. ch. 25-03.1). If not, pass automatically. If it is, check whether the respondent's full name appears anywhere — it should be initials only.
**Pass if**: Not a mental health case, OR respondent consistently uses initials.
**Fail if**: Mental health case and respondent's full name appears.
**Severity**: CORRECTION

#### PRV-003 — Identity Protection: Guardianship/Conservatorship
**Rule**: 14(a)(2) — respondent and family members in guardianship/conservatorship must use initials
**Look for**: Determine if this is a guardianship or conservatorship case. If not, pass automatically. If it is, check that the respondent and family members use initials only.
**Pass if**: Not a guardianship/conservatorship case, OR all protected individuals use initials.
**Fail if**: Guardianship/conservatorship case and protected individuals' names appear.
**Severity**: CORRECTION

#### PRV-004 — Identity Protection: Juvenile Respondent
**Rule**: 14(a)(3) — respondent in a juvenile proceeding must use initials
**Look for**: Determine if this is a juvenile case (indicators: "juvenile", "delinquent", N.D.C.C. ch. 27-20). If not, pass automatically. If it is, check that the juvenile respondent uses initials.
**Pass if**: Not a juvenile case, OR juvenile respondent consistently uses initials.
**Fail if**: Juvenile case and respondent's full name appears.
**Severity**: CORRECTION

#### PRV-005 — Identity Protection: TPR Proceedings
**Rule**: 14(a)(4) — child and family members in TPR proceedings must use initials
**Look for**: Determine if this is a termination of parental rights case ("TPR", "termination of parental rights"). If not, pass automatically. If it is, check that the child and family members use initials.
**Pass if**: Not a TPR case, OR all protected individuals use initials.
**Fail if**: TPR case and protected individuals' full names appear.
**Severity**: CORRECTION

#### PRV-006 — Identity Protection: Sexual Offense Victim
**Rule**: 14(a)(6) — victim or alleged victim of a sexual offense must use initials
**Look for**: Determine if the case involves a sexual offense (sexual assault, rape, gross sexual imposition, N.D.C.C. ch. 12.1-20). If not, pass automatically. If it is, check that the victim is referred to by initials only.
**Pass if**: Not a sexual offense case, OR victim consistently uses initials.
**Fail if**: Sexual offense case and victim's full name appears.
**Severity**: CORRECTION

#### WRT-001 — Writ Petition: Required Content
**Rule**: 21(a)(2) — petition must state relief sought, issues, facts, and reasons
**Look for**: First determine if this is a writ petition (indicators: "supervisory writ", "writ of mandamus", "writ of prohibition", "extraordinary writ"). If not, pass automatically. If it is, check that the petition states (A) relief sought, (B) issues presented, (C) necessary facts, and (D) reasons why a writ should issue.
**Pass if**: Not a writ petition, OR all four elements are present.
**Fail if**: Writ petition missing one or more required elements.
**Severity**: CORRECTION

#### WRT-002 — Writ Petition: Supporting Documents
**Rule**: 21(a)(3) — petition must be accompanied by any document necessary to understand it that is not in the record of a related district court proceeding; such documents must be attached as exhibits (21(a)(3)(B)), and documents already in a related district court record must not be refiled (21(a)(3)(C))
**Look for**: If not a writ petition, pass automatically. If it is, check whether the supporting documents the petition relies on (orders, opinions, briefs, declarations) are attached as exhibits — or, where there is a related district court proceeding, cited to that record under Rule 30 instead.
**Pass if**: Not a writ petition, OR the necessary supporting documents are attached as exhibits or properly cited to a related district court record.
**Fail if**: Writ petition relies on documents that are neither attached as exhibits nor cited to a related district court record, OR refiles as exhibits documents already in a related district court record.
**Severity**: CORRECTION

#### WRT-003 — Writ Petition: Exhibit Citation Format
**Rule**: 21(a)(3)(B), (D) — an exhibit must be cited as (E{exhibit number}:{page within exhibit}), e.g. (E6:12), with paragraph or line numbers after the page if applicable, e.g. (E6:12:¶3) or (E6:12:3); the first reference to each exhibit must identify the document by name
**Look for**: If not a writ petition, pass automatically. If it is, check that (1) exhibit citations use the (E#:#) format with an exhibit number and a page within that exhibit, (2) the first citation of each exhibit names the document (e.g., "Order Denying Motion to Suppress (E6:12)"), and (3) "Id." is not used for exhibit citations (Rule 30(b)(1)).
**Pass if**: Not a writ petition, OR exhibit citations substantially follow the format and first references name the document.
**Fail if**: Writ petition whose exhibit citations do not use the (E#:#) format, omit the page, are left as placeholders, or cite exhibits by letter or description alone; or first references do not identify the document.
**Note**: Before September 1, 2026, this format was permissive ("may refer") and the check was advisory. The amended rule makes it mandatory ("must be cited").
**Severity**: CORRECTION

#### RHR-001 — Rehearing: Points Overlooked or Misapprehended
**Rule**: 40(a)(2) — "state with particularity each point of law or fact that the petitioner believes the court has overlooked or misapprehended"
**Look for**: Specific identification of points of law or fact the petitioner claims the court overlooked or misunderstood. The petition should not merely reargue the case.
**Pass if**: Not a petition for rehearing, OR the petition identifies specific points with particularity.
**Fail if**: Petition for rehearing that fails to identify specific points the court allegedly overlooked or misapprehended, or merely reargues the merits without identifying particular errors.
**Severity**: REJECT

#### RHR-002 — Rehearing: Applicable Rule 28(b) Items
**Rule**: 40(b) — "must include items required under Rule 28(b) that are applicable"
**Look for**: Whether the petition includes applicable Rule 28(b) items, particularly a table of contents (28(b)(1)) and table of authorities (28(b)(2)). For short petitions (under ~5 pages), the absence of a TOC/TOA may be reasonable.
**Pass if**: Not a petition for rehearing, OR the petition includes applicable Rule 28(b) items (or is short enough that their absence is reasonable).
**Fail if**: Petition for rehearing of substantial length that omits a TOC or TOA.
**Severity**: CORRECTION

#### RHR-003 — Rehearing: Supporting Argument
**Rule**: 40(a)(2) — "must argue in support of the petition"
**Look for**: Substantive argument supporting the claim that the court overlooked or misapprehended specific points.
**Pass if**: Not a petition for rehearing, OR the petition contains a substantive argument section.
**Fail if**: Petition for rehearing with no meaningful argument supporting the identified points.
**Severity**: REJECT

#### CIT-002 — ND Case Citation Form (N.D.R.Ct. 11.6)
**Rule**: N.D.R.Ct. 11.6 — form of citations to opinions of the North Dakota Supreme Court and Court of Appeals
**Look for**: Each ND opinion the brief cites, at its first citation in the body and at later citations to it. An entry in the table of authorities is not the initial citation; the rule applies to it separately. What each citation needs:

- *Released on or after January 1, 1997, initial citation:* the medium-neutral cite (YYYY ND ## or YYYY ND App ##) **and** the North Western Reporter volume and initial page when available, e.g. *Smith v. Jones*, 2005 ND 123, ¶ 15, 698 N.W.2d 456. A pinpoint paragraph should immediately follow the sequential number.
- *Released on or after January 1, 1997, subsequent citations:* the paragraph number plus enough to identify the initial citation, e.g. *Smith*, 2005 ND 123, ¶ 20. A short form with no ¶ number does not comply; "Id. ¶ 8" does.
- *Released before 1997:* the initial citation gives the N.W. or N.W.2d volume and page; there is no medium-neutral cite. Subsequent citations give the page number plus enough to identify the initial citation.

**Pass if**: ND citations generally follow these forms.
**Fail if**: A pattern of noncompliance: post-1997 cases cited without a medium-neutral cite; initial citations to post-1997 cases that omit an available N.W. reporter cite; or repeated subsequent citations without paragraph numbers (page numbers, for pre-1997 cases).
**Note**: Advisory — be lenient with an isolated slip, but a recurring form error fails. "When available": an opinion released shortly before the brief was filed may not yet have a reporter cite, so do not fail that omission. CIT-001 (mechanical) flags N.W. cites that lack a medium-neutral cite; this check covers the rest of the rule.
**Severity**: NOTE

## Retired Check IDs

Do not reuse these identifiers; they appear in reports already issued.

- **FMT-010** — *Footnotes double-spaced, same typeface* (Rule 32(a)(5)). Retired because
  the requirement is not distinct from the body's. Rule 32(a)(5) requires 12pt type,
  double spacing subject to a quotation exception, and one typeface throughout; footnotes
  are part of "the text" and carry the same obligations. FMT-006, FMT-008, and FMT-009
  measure all text on the page, footnotes included, so a separate footnote check added no
  coverage — it only ever reported that it could not identify footnotes.

## Recommendation Logic

1. **Hard-rule pass**: Any REJECT-severity failure → REJECT. Any CORRECTION-severity failure → CORRECTION_LETTER. Otherwise → ACCEPT.
2. In the skill workflow, recommendation is computed by `build_report.py` using hard-rule logic only (no API call).
