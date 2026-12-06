# Funding and eligibility

ARIADNE looks for funded PhD positions in the UK (England, Scotland, Wales and Northern Ireland) in any
subject. Whether a position is funded *for this applicant* depends on their fee status (home or
international), which is in the verified facts.

| Category | Meaning |
|---|---|
| full_international | The advert clearly covers international tuition fees and a stipend (so home students are covered too) |
| competition | Funding is competitive, e.g. "Competition funded (Students Worldwide)", or a capped number of fully funded international places |
| unclear | Fees are covered but the advert does not say at which rate, a "waiver" is mentioned, or funding is not specified |
| home_only | Funding only for home (UK) students, UK or EU nationals only, or a scheme limited to one nationality |
| partial | Fees covered at the home or UK rate only, so international students would pay the difference |
| self_funded | No funding: the applicant pays |

How ARIADNE uses the category (in code, not by the model):
- International applicants: home_only and partial are excluded.
- Home applicants: home_only and partial are fine, because home fees and a stipend are covered.
- self_funded is excluded when the applicant chose to skip self funded positions.
- unclear is kept, and the applicant may ask about it once per university.
- Outside the UK, or in a city the applicant excluded: excluded.

Excluded positions go to "Checked and excluded" with the reason.
