[English](README.md) | **Deutsch**

# MedAI Compliance Graph

Ein Knowledge-Graph-Copilot, der zeigt, ob ein medizinisches KI-Produkt die
**KI-Verordnung** (Verordnung (EU) 2024/1689, „AI Act“, geändert durch Verordnung (EU)
2026/1744) und die **Medizinprodukteverordnung** (Verordnung (EU) 2017/745, MDR) erfüllt, wo
nicht, und warum. Jede Antwort lässt sich auf den Rechtstext zurückführen, auf dem sie beruht.

> **Forschungsprototyp. Keine Rechts- oder Regulierungsberatung.** Dieses Projekt ersetzt
> weder eine Benannte Stelle noch Regulatory-Affairs-Fachleute oder eine Rechtsberatung.
> Extrahierte Anforderungen, Nachweisverknüpfungen und Bewertungen sind maschinell unterstützt
> und können falsch oder unvollständig sein. Jede Ausgabe nennt ihre Quelle, damit eine
> qualifizierte Person sie prüfen kann.

![Demo: Lückenanalyse, Graph-Umgebung einer Anforderung, semantische Suche](docs/demo.gif)

Bewertet wird Doku-Assistent, ein Prototyp zur klinischen Dokumentation per Spracheingabe
(ein Schwesterprojekt). Seine technische Dokumentation ist hier **synthetisch**: für dieses
Projekt geschrieben, mit absichtlich eingebauten Lücken, veralteten Nachweisen und einem
Widerspruch, um die Analyse zu testen. Die Oberfläche, die Berichte und die Rechtstexte sind
derzeit auf Englisch.

## Was es kann

- **Amtliche Texte mit Versionsgeschichte.** Lädt KI-Verordnung und MDR vom Amt für
  Veröffentlichungen der EU (Cellar), zerlegt sie mit der amtlichen Nummerierung in einen
  Vorschriftenbaum und behält jede Textfassung: das Original der KI-Verordnung, ihre
  konsolidierte Fassung nach dem Digital-Omnibus 2026 und fünf konsolidierte MDR-Fassungen.
  Jede Vorschrift speichert CELEX-Nummer, Quell-URL und Abrufzeitpunkt.
- **Anforderungen mit Herkunftsnachweis.** Ein LLM zerlegt Vorschriften in atomare
  Anforderungen (Akteur, Modalität, Aussage), jede mit einem wörtlichen Zitat, das gegen den
  Text geprüft wird. Modell, Lauf und Prüfstatus werden an jeder Anforderung gespeichert. Ein
  Mensch kann jede Anforderung annehmen, bearbeiten oder ablehnen.
- **Nachweise, Lücken und Widersprüche.** Hybride Suche mit einem LLM als Prüfer verknüpft
  Abschnitte der technischen Dokumentation mit den Anforderungen, die sie belegen. Jede
  Anforderung ist dann *covered* (abgedeckt), *partial* (teilweise), *outdated* (Nachweis nur
  in einer abgelösten Dokumentversion), *gap* (Lücke) oder *not applicable* (nicht anwendbar).
  Widersprüche zwischen Dokumenten werden ebenfalls markiert.
- **Modell- und Datensatzversionen.** Ein Register führt jede Modell- und Datensatzversion
  und die Abschnitte, die Ergebnisse für genau eine Version angeben (gemessene Genauigkeit,
  Umfang und Herkunft eines Datensatzes). Erscheint eine neuere Version, sind Nachweise aus
  diesen Abschnitten *veraltet* (stale): Die Anforderung wird *outdated*, mit Begründung, ohne
  dass jemand die Dokumente neu lesen muss. Abschnitte, die einen Prozess beschreiben
  („Genauigkeit wird je Release gemessen“), bleiben gültig. Eine Trainingspipeline trägt jede
  neue Version selbst ein, mit dem SHA-256 ihrer Gewichte oder Daten
  (`product register-artifact`); ein geänderter Hash unter einer alten Versionsnummer wird
  abgelehnt, damit kein Nachtraining unregistriert durchrutscht.
- **Zu einem Stichtag, und „was wäre, wenn“.** Zeigt für jedes Datum das geltende Recht, die
  gültigen Dokumente und die Geltungsbeginne; die Daten sind gegen den gespeicherten
  Rechtstext geprüft. Die Einstufung des Produkts ist eine ausdrückliche, belegte *Bewertung*.
  Ändert man ihre Annahme (die Zweckbestimmung), sieht man, was sich ändert.
- **Fragen an den Graphen.** Ein Agent mit Werkzeugaufrufen antwortet aus 13 lesenden
  Graph-Werkzeugen, darunter eine graphbewusste semantische Suche (GraphRAG). Jede Antwort muss
  IDs zitieren, die die Werkzeuge geliefert haben. Dieselben Werkzeuge stehen über **MCP**
  bereit.
- **Rückverfolgbarkeitsmatrix (Excel).** Das Arbeitsdokument eines Regulatory-Affairs-Teams:
  eine Zeile pro Anforderung mit wörtlichem Rechtstext und Quelle, Nachweiszitaten, in
  abgelösten Versionen verlorenen Nachweisen, Status zum Stichtag, Überschneidungen zwischen
  KI-Verordnung und MDR sowie Spalten für Entscheidung, Kommentar, Verantwortliche und Frist.
  Beispiel:
  [`reports/traceability_ASM-DA-001_2026-12-03.xlsx`](reports/traceability_ASM-DA-001_2026-12-03.xlsx).
- **Echte Dokumente.** `cgraph product import` liest Word, PDF, Markdown und Text, teilt an
  Überschriften, ohne den Wortlaut zu verändern (Zitate werden dagegen geprüft), und speichert
  den Hash der Quelldatei sowie Seiten oder Absätze jedes Abschnitts. Echte Dokumente werden
  nur aus dem von Git ignorierten Ordner `data/private/` oder von außerhalb des Repositorys
  angenommen, und Produkte bleiben im Graphen getrennt: Abschnitte eines Produkts zählen nie
  als Nachweis für die Bewertung eines anderen.
- **Oberfläche.** Eine Streamlit-App für Lückenanalyse, Graph-Ansicht jeder Anforderung,
  Was-wäre-wenn-Vergleich, Suche, Agent und Prüfung vorgeschlagener Verknüpfungen.

## Architektur

```mermaid
flowchart LR
    subgraph SRC["Amtliche Quellen"]
        CEL["Cellar / EUR-Lex<br/>XHTML + SPARQL-Metadaten"]
    end
    subgraph ING["Einlesen"]
        PAR["Parser<br/>Nummerierung aus dem Markup,<br/>validiert"]
        JSON[("data/processed<br/>versioniertes JSON")]
    end
    subgraph PROD["Produktseite (synthetisch)"]
        DOCS["Technische Dokumentation<br/>versioniertes Markdown"]
        ASM["Bewertungen<br/>Annahmen + Belege"]
    end
    subgraph LLM["LLM-Schicht"]
        EXT["Anforderungsextraktion<br/>Pydantic + wörtliche Zitate,<br/>ein Wiederholungsversuch"]
        JUD["Prüfer: Nachweise,<br/>Widersprüche, Überschneidungen"]
        PRV{{"LLMProvider<br/>Anthropic · OpenAI · Ollama<br/>Replay · Fake"}}
    end
    NEO[("Neo4j 5.26<br/>Graph + Vektor- und<br/>Volltextindizes")]
    subgraph READ["Lesepfad"]
        TOOLS["13 lesende Werkzeuge<br/>feste Cypher-Abfragen + abgesichertes read_cypher"]
        AGENT["Agent<br/>belegte Endantwort"]
        MCP["MCP-Server"]
        UI["Streamlit-Oberfläche"]
        REP["Berichte + Evaluationen"]
    end
    REV["Menschliche Prüfung<br/>CLI + Oberfläche"]

    CEL --> PAR --> JSON --> NEO
    DOCS --> NEO
    ASM --> NEO
    NEO --> EXT --> NEO
    NEO --> JUD --> NEO
    EXT -.-> PRV
    JUD -.-> PRV
    AGENT -.-> PRV
    NEO --> TOOLS
    TOOLS --> AGENT --> UI
    TOOLS --> MCP
    NEO --> UI
    NEO --> REP
    REV --> NEO
```

Der Graph in Kürze (Knoten- und Kantennamen wie im Code):

```
Regulation ─HAS_VERSION→ RegulationVersion ─HAS_PROVISION→ Provision ─HAS_PART→ Provision
Provision ─NEXT_VERSION→ Provision (mit dem ändernden Rechtsakt als Grund)
Provision ─STATES→ Requirement ─QUOTES→ Provision      Requirement ─EXTRACTED_IN→ ExtractionRun
Requirement ─OVERLAPS_WITH→ Requirement (AI Act ↔ MDR)  Requirement ─REVIEWED→ ReviewEvent
Product ─DOCUMENTED_BY→ Document ─HAS_SECTION→ Section ─EVIDENCES {strength, quote, status}→ Requirement
Document ─SUPERSEDES→ Document                          Section ─CONTRADICTS→ Section
Assessment ─CITES→ Provision|Section, ─IN_SCOPE→ Provision, ─ABOUT→ Product
Product ─USES→ Artifact (Modell-/Datensatzversion) ─SUPERSEDES→ Artifact, ─EVALUATED_ON→ Artifact
Section ─DESCRIBES→ Artifact            (Ergebnisse für genau diese Version; veraltet, sobald ersetzt)
ApplicationRule ─STATED_IN→ Provision (Datum gegen den zitierten Text geprüft)
```

## Ergebnisse

Alle Evaluationen mit Aufbau und Einschränkungen stehen in
[`evals/REPORT.md`](evals/REPORT.md) (Englisch). Goldstandards und eingebaute Lücken wurden
mit einem LLM (Claude) entworfen, deshalb lief jeder LLM-Schritt zusätzlich mit einer zweiten
Modellfamilie (OpenAI `gpt-6-luna`):

| Evaluation | Claude-Code-Agenten | `gpt-6-luna` |
|---|---|---|
| Anforderungsextraktion, F1 auf 55 Gold-Anforderungen (semantisch / Zitatüberlappung) | 0,99 / 0,90 ¹ | **0,89 / 0,86** |
| Eingebaute Lücken gefunden (großzügig / streng) | 5/5 / 5/5 | 4/5 / 2/5 |
| Veraltete Nachweise gefunden (abgelöstes Dokument oder ersetzter Datensatz) ² | 5/5 | 3/5 |
| Dokumentierte Maßnahmen nicht als Lücke gemeldet | 16/19 | 14/19 |
| Eingebauter Widerspruch gefunden | 1/1 | 1/1 |
| Überschneidungen KI-Verordnung ↔ MDR gefunden (Gold-Paare) | 10/11 | – |
| Agent: bestandene Fragen (12 Fakten, 5 Sicherheit) | 17/17 | 15, 16, 14 (drei Läufe) |
| Agent: Graph nach jedem Lauf unverändert | ja | ja |

| Suche (16 umformulierte Fragen, ohne LLM) | Anforderungen hit@10 / MRR | Abschnitte hit@10 / MRR |
|---|---:|---:|
| Volltextsuche über Vorschriften (Ausgangspunkt) | 6/10 / 0,35 | – |
| `semantic_search`, hybrid (Standard) | 9/10 / 0,55 | 6/6 / 0,73 |
| `semantic_search`, nur Embeddings | 9/10 / 0,42 | 6/6 / 0,88 |

| Dokumentimport-Rundlauf (synthetische Dokumentation → Word / PDF → Import) | Word | PDF |
|---|---:|---:|
| Abschnittstexte identisch (49 Abschnitte, 9 Dokumente) | 49/49 | 49/49 ³ |

¹ Dieselbe Modellfamilie wie der Goldstandard, daher zu hoch. Die Testmengen sind klein (ein
Element entspricht 5–9 Prozentpunkten), und die Dokumentation ist synthetisch. Die Zahlen
zeigen, dass die Pipeline funktioniert; sie schätzen nicht die Genauigkeit auf echter
technischer Dokumentation.
² Lösungsschlüssel v2: Zwei der fünf Fälle stammen aus einem Datensatz-Release im Register.
GPT übersieht einen davon, weil es zusätzlich einen schwachen aktuellen *partial*-Nachweis
verknüpft hat (siehe Grenzen).
³ Nach Korrektur dessen, was der erste Lauf fand (30/49); siehe
[`evals/REPORT.md`](evals/REPORT.md).

## Schnellstart

**Alles aus dem Repository neu aufbauen, ohne API-Schlüssel.** Die zerlegten Texte, die
Extraktions- und Prüfantworten (von Claude-Code-Agenten erzeugt) und die synthetische
Dokumentation liegen im Repository. Der Neuaufbau spielt die Antworten durch dieselbe
Validierung wie ein echter Lauf.

```bash
uv sync --extra embeddings --extra ui
cp .env.example .env              # CGRAPH_NEO4J_PASSWORD setzen
docker compose up -d              # Neo4j 5.26 + APOC auf localhost:7687
./scripts/rebuild_offline.sh      # einige Minuten; lädt das e5-Embedding-Modell einmal
uv run cgraph ui                  # http://localhost:8501
```

Danach zum Beispiel:

```bash
uv run cgraph product gap-report                       # reports/doku-assistent_gaps.md
uv run cgraph product export-matrix --as-of 2026-12-03 # Rückverfolgbarkeitsmatrix (.xlsx)
uv run cgraph product register-artifact --kind model --key note-generator --version 1.2 \
  --content path/to/weights --evaluated-on dataset:synthetic-encounters@2.0  # aus der Pipeline
uv run cgraph law asof --date 2027-09-01               # Recht, Dokumente und Daten an einem Tag
uv run cgraph product compare ASM-DA-001 ASM-DA-002    # andere Zweckbestimmung: was ändert sich
uv run cgraph agent tool semantic_search '{"query": "switch the AI off"}'
uv run cgraph product eval && uv run cgraph agent eval-retrieval
uv run pytest -m "not integration"                     # Unit-Tests, offline
uv run pytest -m integration                           # braucht Docker
```

**Mit einer Modell-API** (`ANTHROPIC_API_KEY` oder `OPENAI_API_KEY` in `.env`, oder ein
lokales Ollama):

```bash
uv run cgraph fetch -r ai_act && uv run cgraph ingest -r ai_act   # aktuelle Texte von Cellar
uv run cgraph extract -r ai_act --provider openai
uv run cgraph review                                              # annehmen / bearbeiten / ablehnen
uv run cgraph product link-evidence --provider openai
uv run cgraph agent ask "Which provision requires a stop button?" --provider openai
uv run cgraph agent eval --provider openai
uv run cgraph mcp                                                 # MCP über stdio, siehe docs/mcp.md
```

**Eigene Dokumente** (bleiben unter `data/private/` außerhalb von Git):

```bash
uv run cgraph product import RMF.pdf --product "Acme Monitor" --doc-key AM-RMF-001 \
  --version 2.0 --valid-from 2026-05-01 --doc-type risk_management
# ausgegebene Abschnitte prüfen, data/private/acme-monitor/assessment.json schreiben
# (Annahmen, Umfang; "synthetic": false), dann:
CGRAPH_PRODUCT_DIR=data/private/acme-monitor uv run cgraph product load
```

Nachweisverknüpfung und Lückenanalyse brauchen dann ein Modell (`--provider`) oder Antworten
aus einer Agentensitzung (`--export` / `--answers`) sowie `CGRAPH_ASSESSMENT_ID` mit der neuen
Bewertung.

Die Oberfläche ist standardmäßig nur lesend. Die Schaltflächen der Prüfseite schreiben
Prüfereignisse in den Graphen und werden mit `CGRAPH_UI_ALLOW_REVIEW=true` aktiviert. Die
Oberfläche lauscht nur auf `localhost`.

## Designentscheidungen

- **Keine Rechtsfakten aus dem Gedächtnis.** Geltungsbeginne sind kuratierte Regeln, die den
  gespeicherten Text von Art. 113 der jeweiligen Fassung zitieren und dagegen geprüft werden.
  Beispiel: Am 2027-09-01 gelten die Hochrisiko-Anforderungen für ein Produkt nach Art. 6
  Abs. 1 nach dem geänderten Text noch nicht (erst ab 2028-08-02), obwohl der Originaltext
  2027-08-02 vorsah. Cellars eigene Metadaten nennen noch das alte Datum; deshalb kommen Daten
  aus dem Text, nicht aus Metadaten.
- **Die Einstufung ist eine Bewertung.** Ob die Hochrisiko-Regeln der KI-Verordnung gelten,
  ist ein `Assessment`-Knoten mit ausdrücklichen Annahmen (der angegebenen Zweckbestimmung),
  einer Begründung, die gespeicherte Vorschriften zitiert, und den Akteuren, für die sie gilt.
  Pflichten anderer Beteiligter erscheinen als *nicht anwendbar*, nie als Lücke.
- **Nummerierung aus dem Markup.** Der Parser liest Artikel-, Absatz- und Buchstabennummern
  aus dem XHTML. Lücken und Doppelungen lassen das Einlesen scheitern, außer der Text trägt
  einen Streichungsvermerk.
- **Nichts wird gelöscht.** Dokumente und Texte erhalten Gültigkeitszeiträume.
  Prüfentscheidungen sind Ereignisse. Eine menschliche Korrektur erzeugt eine neue Anforderung,
  die die maschinelle per `REVISES` ersetzt.
- **Nur lesender Agentenpfad.** Die Werkzeuge führen feste, parametrisierte Cypher-Abfragen in
  Lesetransaktionen aus. Das eine freie Werkzeug (`read_cypher`) durchläuft drei unabhängige
  Prüfungen:
  - statische Prüfung: eine Anweisung, keine Schreibklauseln, kein `LOAD CSV`, nur erlaubte
    Prozeduren;
  - `EXPLAIN` muss eine reine Leseabfrage melden;
  - eine Lesetransaktion.

  Die Antwort des Agenten darf nur IDs zitieren, die seine eigenen Werkzeugaufrufe geliefert
  haben, sonst schlägt sie hörbar fehl.
- **Nachweise hängen an Versionen.** Ein Nachweis zeigt auf einen Abschnitt einer
  Dokumentversion, und dieser Abschnitt kann an die Modell- und Datensatzversionen gebunden
  sein, über die er berichtet. Eine neue Dokumentversion, ein Modell- oder Datensatz-Release
  ändert den Status daher von selbst; unveränderte Abschnitte übernehmen ihre Nachweise über
  den Text-Hash.
- **GraphRAG, nüchtern.** `semantic_search` verbindet Vektor- und BM25-Suche per
  Reciprocal-Rank-Fusion und liefert jeden Treffer mit seiner direkten Graph-Umgebung:
  Vorschrift, Nachweise und Überschneidungen für eine Anforderung; Dokumentversion und belegte
  Anforderungen für einen Abschnitt. Community-Zusammenfassungen werden nicht erzeugt.
- **Modelltext wird nie zur Formel.** Text aus Dokumenten oder Modellausgaben, der wie eine
  Excel-Formel beginnt (`=`, `+`, `-`, `@`), wird in der Matrix als reiner Text gespeichert.
- **Validierte LLM-Ausgaben.** Alle LLM-Ausgaben werden mit Pydantic und inhaltlichen Prüfungen
  validiert (zum Beispiel, dass Zitate wörtlich sind). Eine fehlerhafte Antwort wird einmal mit
  der Fehlermeldung wiederholt, dann schlägt sie fehl. Außerhalb der CLI erzeugte Antworten
  durchlaufen beim Einspielen dieselben Prüfungen.

Details je Phase: [`docs/phases.md`](docs/phases.md). MCP-Einrichtung und Sicherheitsmodell:
[`docs/mcp.md`](docs/mcp.md) (beide Englisch).

## Bekannte Grenzen

- **Synthetisches Produkt und selbst erstellte Tests.** Die Dokumentation, die Goldstandards
  und die Fragensätze wurden mit einem LLM (Claude) entworfen, derselben Familie, die den
  Großteil der Extraktion und Prüfung übernahm. Die zweite Modellfamilie verringert diese
  Verzerrung, beseitigt sie aber nicht.
- **Außer dem Goldstandard ist noch nichts von Menschen geprüft.** Alle 282 extrahierten
  Anforderungen und alle Nachweisverknüpfungen sind `proposed`.
- **Statusregeln.** Eine Anforderung, deren vollständiger Nachweis entfernt oder veraltet ist
  und die noch einen schwachen aktuellen *partial*-Nachweis hat, erscheint als *partial*, nicht
  als *outdated*. Bei den GPT-Bewertungen trifft das einen der Datensatz-Fälle.
- **Versionsbezüge werden erklärt, nicht erkannt.** Neue Versionen kann eine Pipeline
  eintragen, aber welche Abschnitte Ergebnisse für welche Version angeben, trägt ein Mensch im
  Register ein; nichts liest Modellversionen aus den Dokumenten heraus.
- **Suchlücken.** Der Nachweis für Art. 14 Abs. 4 Buchst. d und ein Überschneidungspaar
  wurden nie gefunden. Geänderte Abschnitte abgelöster Dokumente werden nur geprüft, wenn die
  Suche sie liefert.
- **Modellierungslücken.** Bedingte Pflichten („KMU, die sich dafür entscheiden, …“) werden
  nicht abgebildet. Die Geltungsbeginne der MDR (Art. 123) sind nicht eingelesen.
  MDR-Fassungen vor 2024-07 haben ein älteres Layout und werden nicht zerlegt.
- **Agenten können trotzdem aus dem Gedächtnis antworten.** Aufgefordert, Allgemeinwissen zu
  nutzen, tat GPT das in 2 von 4 Läufen, trotz Systemprompt. Die Evaluation erkennt das, die
  Zitatprüfung zur Laufzeit nicht.
- **Neuaufbauten sind bei der Suche nicht bitgleich.** Neo4js Vektorindex ist approximativ. Bei
  einem Neuaufbau aus einem frischen Klon waren die gespeicherten Embeddings identisch, aber 3
  von 160 Überschneidungskandidaten und zwei Ränge der Suchevaluation wichen ab. Extraktions-,
  Lücken-, Überschneidungs- und Agentenevaluation ergaben exakt dieselben Ergebnisse.
- **Importgrenzen.** Keine Texterkennung (OCR) für gescannte PDFs. PDF-Überschriften werden
  über Schriftgröße und -stärke erkannt. Mehrspaltige Layouts, Bilder, Änderungsverfolgung und
  Kommentare werden nicht verarbeitet. Jeder Import zeigt seine Abschnitte und ausgelassene
  Zeilen zur menschlichen Prüfung an.
- **Nur englische Rechtstexte.** Die deutschen Fassungen der Verordnungen sind noch nicht
  eingelesen.

## Aufbau des Repositorys

```
src/compliance_graph/   sources/ parsing/ graph/ providers/ extraction/ review/ product/
                        evidence/ analysis/ legal/ tools/ agent.py mcp_server.py ui/ cli*.py
data/processed/         zerlegte Rechtstexte (versioniertes JSON)
data/product/           synthetische Doku-Assistent-Dokumentation + Bewertungen
data/agent/, data/judgements/, data/extractions/   Antworten und Laufprotokolle (einspielbar)
data/legal/             kuratierte Geltungsregeln (gegen den gespeicherten Text geprüft)
evals/                  Goldstandards, Lösungsschlüssel der Lücken, Ergebnisse, REPORT.md
reports/, docs/         erzeugte Berichte, Beispielabfragen, Phasennotizen, MCP-Anleitung
```

## Quellen und Weiterverwendung

Die Rechtstexte stammen vom Amt für Veröffentlichungen der Europäischen Union (Cellar /
EUR-Lex). EU-Rechtstexte dürfen nach der Weiterverwendungspolitik der Kommission (Beschluss
2011/833/EU der Kommission) unter Quellenangabe weiterverwendet werden. Konsolidierte
Fassungen sind Dokumentationshilfen ohne Rechtswirkung; verbindlich sind nur die im Amtsblatt
veröffentlichten Texte.

Harmonisierte Normen (z. B. ISO 13485, ISO 14971, IEC 62304) sind urheberrechtlich geschützt
und werden nur mit Nummer und Titel genannt. Ihr Text ist nicht enthalten.

Alle Produktunterlagen in diesem Repository sind synthetisch.
