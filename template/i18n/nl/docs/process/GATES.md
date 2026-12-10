# Gates en overrides

Tussen een idee en productie staan vijf gates. Elke gate heeft een duidelijke eigenaar, een checklist en, waar mogelijk, een geautomatiseerd handhavingspunt, zodat de regel er niet van afhangt dat iemand eraan denkt.

| Gate | Tussen | Eigenaar | Afgedwongen door |
|---|---|---|---|
| **G1 Decision** | Discovery → Backlog | Mens (PO) | Status in de tracker: alleen mensen voeren `/decide` uit |
| **G2 Ready** | Backlog → Ready | Mens keurt de spec goed | Label `agent-ready`; agents bouwen alleen issues met `agent-ready` |
| **G3 Verified** | In Progress → UAT | Geautomatiseerde checks + onafhankelijke reviewer-agent (+ mens voor beschermde gebieden) | Verplichte checks `ci`, `secrets`, `dependencies`, `ai-review`, `security-review` |
| **G4 Accepted** | UAT → merge | Menselijke tester | Verplichte check `release-gate` (vereist het PR-label `uat-passed` of `gate-override`). Alleen labels van de eigenaar of een vervangende goedkeurder tellen. |
| **G5 Released** | merge → productie | Mens (PO) | GitHub-environment `production` met verplichte reviewer |

De tabel toont de volgorde van checks-first. In de standaardflow test-first komt G4 vóór G3: je test eerst de branch van de agent, en daarna draaien de checks één keer op wat je hebt goedgekeurd (zie de checklist van G4).

---

## Checklist voor G1 Decision

De beoordeling (of, voor een idee dat als prototype is gebouwd, de notities bij het prototype uit `/spike`) moet bevatten:
- [ ] Probleemstelling en voor wie het is
- [ ] Schatting van de waarde met bewijs (of expliciet "nog geen bewijs")
- [ ] Omvang van de inspanning met onderbouwing vanuit de codebase
- [ ] Risico's: security, gegevensbescherming (bijv. AVG/GDPR), regelgeving, operationeel
- [ ] Minstens twee opties plus "niets doen"
- [ ] Een aanbeveling

De mens antwoordt met een van deze: **approve** (met prioriteit), **park** (met een aanleiding om er later op terug te komen), **reject** (met reden). Bij een prototype probeert de mens het eerst uit (`/test`), zodat de beslissing berust op het gebruik ervan en niet op erover lezen.

## G2 Definition of Ready

Een issue mag `agent-ready` alleen krijgen als:
- [ ] De spec bestaat in `docs/specs/` en vanuit het issue gelinkt is
- [ ] Acceptatiecriteria geschreven zijn als Given / When / Then en elk ervan testbaar is
- [ ] Scope en **buiten scope** expliciet zijn
- [ ] Bestanden/modules die waarschijnlijk geraakt worden, zijn opgesomd
- [ ] De impact op data, migraties en config vermeld is (of "geen")
- [ ] Een plan voor unittests en een UAT-schets erin staan
- [ ] De omvang ≤ 1 dag agentwerk is (~400 gewijzigde regels); anders opsplitsen in sub-issues
- [ ] Geraakte beschermde gebieden gemarkeerd zijn (label `human-review` toegevoegd)
- [ ] De prioriteit ingesteld is
- [ ] Een mens de spec heeft goedgekeurd

## G3 Verified (Definition of Done voor code)

- [ ] Elk acceptatiecriterium heeft minstens één geautomatiseerde test
- [ ] `make check` slaagt lokaal en in CI (lint, types, unittests, build)
- [ ] Geen wijzigingen in de diff die er niets mee te maken hebben
- [ ] Docs die door de wijziging geraakt worden, zijn bijgewerkt (`ARCHITECTURE.md`, API-docs, lijst met omgevingsvariabelen)
- [ ] Geen secrets, geen echte persoonsgegevens in code, tests of fixtures
- [ ] De PR-beschrijving volgt de template en linkt het issue (`Refs #123` op GitHub Projects, het ID in de titel op Linear)
- [ ] Check `secrets` groen: geen sleutels, tokens of wachtwoorden in welke commit van de PR ook
- [ ] Check `dependencies` groen: geen bekende kwetsbaarheden van niveau high/critical
- [ ] `ai-review` groen: de onafhankelijke reviewer-agent vond geen blokkerende problemen
- [ ] `security-review` groen: de security review van Claude vond geen kwetsbaarheden
- [ ] Menselijke code review gedaan als het label `human-review` aanwezig is

### Hoe code review werkt

De review bestaat uit lagen, zodat **geen enkele agent ooit zijn eigen werk reviewt** en **secrets worden opgevangen door deterministische tools, niet door een oordeel**.

| Laag | Wanneer | Wat | Wie / wat doet het |
|---|---|---|---|
| 1. Lokale secret-bewaking | Voor elke commit | Blokkeert commits met sleutels/tokens | gitleaks via de git pre-commit-hook (iedereen, elke tool), plus hooks van de agent-tool waar dat kan (Claude Code; Grok) |
| 2. Zelfcontrole | Voordat er een PR wordt geopend | `make check` + `/security-review` op de eigen wijzigingen | De bouwende agent |
| 3. Deterministische CI | Elke push naar een PR | Tests, lint, types, secret-scan van elke commit, dependency-audit | GitHub Actions (`ci`, `secrets`, `dependencies`) |
| 4. Onafhankelijke AI-review | Elke push naar een PR (niet bij drafts of PR's met alleen docs) | Overeenstemming met de spec, eerlijke tests, correctheid, projectregels; beveiligingskwetsbaarheden | Een aparte Claude in GitHub Actions die de code nooit heeft zien schrijven (`ai-review`, `security-review`) |
| 5. Menselijke review | PR's met het label `human-review` | Beschermde gebieden: kernlogica, auth, betalingen, persoonsgegevens, migraties, infra | Product owner of een aangewezen developer |
| 6. Menselijke acceptatie | Elke PR met code | Het gedrag werkt echt (G4 UAT) | Product owner |

**Regels voor de reviewcyclus**
- De bouwende agent leest het commentaar van de reviewer, lost elk **Blocking**-item op en pusht; de reviews draaien automatisch opnieuw.
- Als de bouwende agent vindt dat een bevinding niet klopt, antwoordt hij op de PR met uitleg waarom en vraagt hij het de mens. Hij blijft nooit in cirkels discussiëren: **na twee reviewrondes** die nog steeds falen, stopt hij en draagt hij het over aan de mens.
- Alleen een mens kan een AI-review overrulen, met het PR-label `ai-review-overruled`. Dit wordt op de PR vastgelegd. Het telt alleen als het account dat het toevoegde `product_owner_github` of een van `backup_approvers_github` in `haam.config.json` op de basisbranch is, nooit een bot.
- AI-reviewers kunnen niet goedkeuren of mergen. Ze kunnen alleen blokkeren.

### Als er ooit een secret op GitHub belandt
1. **Trek hem direct in en vervang hem** bij de provider. Ga ervan uit dat hij gecompromitteerd is; hem uit de code halen maakt het lek niet ongedaan.
2. Haal hem uit de code; gebruik een omgevingsvariabele die in `.env.example` gedocumenteerd is.
3. Een repo-admin herschrijft de geschiedenis van de branch vóór de merge (een nieuwe commit is niet genoeg).
4. Maak een `/bug` aan met prioriteit Urgent om vast te leggen wat er gebeurd is en wat er vervangen is (zet de secret zelf er nooit in).

**De instellingen van de product owner veranderen hoe G3 draait, niet wie er beslist** (`/haam-settings`):
- `ci`: bij elke PR, lokaal (`ci-local`, gepost door `haam.py local-ci` op de computer van de product owner), of uit.
- `review`: GitHub, lokaal, alleen beschermde gebieden, of uit.
- `nightly`.

De verplichte checks volgen de instellingen (`settings --apply`). De secret-scan draait altijd.

## G4 Accepted (UAT)

In de standaardflow test-first komt G4 vóór G3: de product owner test de gepushte branch van de agent voordat er een PR bestaat, en G3 controleert daarna precies de commit die is goedgekeurd (`haam.py publish`, daarna `ship`, dat al het andere weigert).

**Route zonder UAT:** G4 wordt dan vooraf beslist. Als de product owner een issue markeert met `uat:skip` (in `/triage`, of "spec approved, no UAT"), opent de agent de PR met hetzelfde label en slaagt `release-gate` zodra elk issue waarvoor de PR is dat label heeft (GitHub Projects: de gate leest de issues; Linear: hij vertrouwt het label van de PR). Nooit als de PR een beschermd gebied wijzigt: de gate vergelijkt de gewijzigde bestanden met `protected_paths` in `haam.config.json` op `main` (standaard de configuratie van agents en CI, plus die van het project zelf), voegt `human-review` toe en houdt de route dicht, wat de labels ook zeggen. Een update van de kit gaat dus nooit via deze route: die wijzigt de configuratie van agents, en die review en zet je zelf live. G3 geldt nog steeds volledig, en auto-merge (vereist `HAAM_PROJECT_TOKEN`) merget alleen als elke verplichte check slaagt. Er is geen auto-merge op Linear, en ook niet als CI of een van de AI-reviews ergens anders draait dan op GitHub bij elke PR (auto-merge vereist `ci: every-pr` en `review: github`): lokale resultaten zijn niet bestand tegen manipulatie en beperkte checks zijn op zichzelf niet genoeg, dus de product owner zet die PR's van de route zelf live (`ship`), en dat blijft één beslissing voor vele. Alleen een beslissing van een mens voegt `uat:skip` toe aan een issue (`issue create` en `issue label` weigeren het zonder `--human`).

**Docs-route:** een PR met alleen docs (alleen `docs/**` en `*.md`) heeft nooit UAT nodig, en CI en de AI-reviews laten hem door zonder te draaien. Iemand moet hem nog wel mergen: de eigenaar, tenzij die `docs_merge: auto` instelt (GitHub Projects, met de secret `HAAM_PROJECT_TOKEN`). Dan zet de gate auto-merge aan voor een PR met alleen docs waarvan alle bestanden epic-briefings, specs of beoordelingen zijn (`docs/epics/`, `docs/specs/`, `docs/assessments/`), en die merget vanzelf zodra zijn checks slagen. Wat agents als regels lezen, merget nog steeds de eigenaar: `docs/process/`, `docs/product/`, ADR's in `docs/decisions/`, `AGENTS.md`, de skills en alles in `protected_paths`. Agents mergen nooit, in geen enkel geval. Een goedgekeurde spec die zo wordt veranderd, valt toch op: de reviewer van de build-PR vergelijkt `docs/specs/` met de goedgekeurde commit.

**Teammodus:** met `mode: team` op `main` bewaken de mensen in `team_github` de gates naast de eigenaar en de reserve-goedkeurders: hun `uat-passed`, `uat:skip`, `gate-override` met de opmerking `OVERRIDE:` en `ai-review-overruled` tellen zoals die van de eigenaar. Wie een wijziging bouwde, test die dus zelf, keurt hem goed en levert hem, en niets op weg naar productie wacht op de eigenaar. De eigenaar houdt één hendel op elke wijziging: het label `owner-test` op het issue. Dan tellen alleen de goedkeuring en de override van de eigenaar (of een reserve-goedkeurder), en de route zonder UAT is dicht. Een bot telt nooit, en zonder `product_owner_github` telt niemand.

**Baan van de agents** (de instelling `uat: agents-verify`, GitHub Projects): G4 gaat per geval. Elk geval van een plan zegt in de kolom `Where` van het plan waar het te laten zien is: `test` (een testrun, een lokale run of een testomgeving), `simulator` (een simulator of emulator), `device` (alleen een echte telefoon of een ander echt apparaat) of `person` (het oordeel van een mens: nieuw ontwerp of nieuwe tekst, gevoel of snelheid). Een nieuwe chat die de wijziging niet bouwde, voert op de overgedragen commit elk `test`- en `simulator`-geval uit en legt het oordeel vast met eigen markeringen, nooit `uat` of `uat-passed`. Zijn dat alle gevallen, dan is het ticket gecontroleerd (de commitstatus `agent-verified`, het label `verified-by-agents`, een opmerking `🔎 Verified by agents`) en is er geen test van de product owner nodig. Anders is het deels gecontroleerd (het label `partly-verified`, een opmerking `🔎 Partly verified by agents` die de gevallen noemt): alleen de `device`- en `person`-gevallen komen bij de product owner, in `UAT`, de gecontroleerde worden niet opnieuw gevraagd, en het ticket gaat live op de eigen goedkeuring van de product owner. Een wijziging onder `owner_test_paths` (de eigen gebieden van de product owner; een hernoemd bestand telt met beide namen) houdt op dezelfde manier zijn goedkeuring, nadat de controlerende agent elk geval uitvoerde dat hij kon uitvoeren. `haam.py lane <ID>` beslist, en dit blijft in zijn geheel de test van de product owner: het label `owner-test`, herwerk na een mislukte test van de product owner, commits die uit een prototype zijn overgenomen, en een plan zonder kolom `Where` of zonder geval dat een agent kan laten zien. De product owner krijgt het te horen, kan elk ticket vóór `ship` terughalen (`test <ID> myself` zet het label `owner-test`, dat alleen hij weghaalt), en niets gaat live zonder zijn `ship`. Een push na de controle maakt er een einde aan, tenzij die alleen `docs/uat/` of `docs/changes/` verandert. De eerste `agents_verify_shadow` gecontroleerde tickets (standaard 10) gaan daarnaast ook naar jouw test, en één op de 10 wordt opnieuw gecontroleerd met een ander model (`spot-check`). Zet je `uat` terug op `owner-decides`, dan is elk ticket dat nog niet live is weer jouw test. Deels gecontroleerde tickets tellen ook mee voor de schaduwstart en de steekproeven (tijdens de schaduwstart test de product owner ook hun gecontroleerde gevallen). Keurt de product owner zijn deel van een deels gecontroleerd ticket af, dan gaat het herstelwerk eerst weer naar een controleur, en komt daarna alleen zijn deel bij hem terug. In teammodus is het deel voor een persoon van het teamlid wiens chat het ticket bouwde, tenzij het issue `owner-test` heeft, en het oordeel `needs-owner` van de controleur zet geen `owner-test`.

- [ ] Het UAT-plan bestaat in `docs/uat/` met genummerde stappen en verwachte resultaten
- [ ] Een mens heeft het lokaal op de branch uitgevoerd (test-first: de gepushte branch van de agent, vóór elke PR; checks-first: de branch van de PR)
- [ ] Alle stappen slagen, of fouten zijn vastgelegd en geaccepteerd als vervolgissues
- [ ] De goedkeuring van de mens (`/test` of `/uat-result <ID> pass`) voegt het label `uat-passed` toe aan de PR (test-first: `publish` legt het ook vast op de geteste commit als de status `uat`)
- [ ] De goedkeuring dekt de code die gemerged wordt: een push daarna verwijdert `uat-passed` (`gates.yml`), tenzij de nieuwe head de geteste commit is; `ship` merget alleen die commit

## G5 Released

- [ ] PR naar `main` gemerged door een mens, of door `haam.py ship --human` nadat de mens `ship` zei
- [ ] Productiedeploy goedgekeurd (environment `production`): in GitHub, of door `ship` op het woord van de mens
- [ ] Smoke check na de deploy geslaagd (`make smoke`, als die bestaat)
- [ ] Het issue staat op Done (`ship`, of `/release` voor wijzigingen die op een andere manier gemerged zijn); de release note in `docs/changes/` ging mee

---

## Overrides

Soms staat productie in brand of wacht een deadline niet. Daarvoor zijn overrides, en die zijn **alleen voor mensen**.

### Niveau 1: UAT overslaan (meest voorkomend)
Gebruik dit als de fix dringend is en door tests geverifieerd, maar er geen tijd is voor een volledige UAT-cyclus.

1. De mens voert `/override <ID> "<reason>"` uit (voor een PR zonder issue: `/override PR <number> "<reason>"`), of plaatst met de hand het commentaar `OVERRIDE: <reason>` op de PR (het commentaar moet beginnen met `OVERRIDE:`) en voegt het PR-label `gate-override` toe. Beide tellen alleen vanaf het account van de eigenaar of een vervangende goedkeurder (`product_owner_github`, `backup_approvers_github` in `haam.config.json` op main), nooit van een bot; hetzelfde geldt voor `uat-passed` en voor de `uat:skip` van de issue. Zolang agents zich bij GitHub aanmelden als de eigenaar, kan GitHub de eigenaar niet van een agent onderscheiden: dit houdt bots en elk ander account tegen, niet een agent die de regels negeert. De release-gate draait vanuit de kopie van `gates.yml` op main (`pull_request_target`), dus een PR kan de gate die hem beoordeelt niet herschrijven.
2. De check `release-gate` slaagt op het override-label.
3. CI (check `ci`) **moet nog steeds slagen**.
4. Als de PR een issue heeft, maakt de agent een vervolgissue aan in de tracker: `Post-override UAT for <ID>` (prioriteit High, label `stream:bug`, `override-followup`), zodat de overgeslagen verificatie achteraf toch gebeurt.

### Niveau 2: noodomzeiling (zeldzaam)
Gebruik dit alleen als CI zelf kapot is of een fix voor productie blokkeert.

1. Een admin van de repository merget met "bypass branch protections" in GitHub.
2. De admin plaatst het commentaar `EMERGENCY BYPASS: <reason>` op de PR.
3. Er wordt een vervolgissue aangemaakt zoals hierboven, plus een tweede om op te lossen wat CI blokkeerde.

### Regels voor overrides
- Agents voegen **nooit** `gate-override` toe, omzeilen nooit beschermingen en stellen nooit een override voor, tenzij de mens er zelf over begint.
- Elke override moet een geschreven reden op de PR hebben.
- Overrides worden besproken bij de wekelijkse backlog-review: filter de tracker op het label `override-followup`.
