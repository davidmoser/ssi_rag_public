"""System prompts, chosen by name in a config (`system_prompt: exam`). Placeholders: {as_of}, {language}.

Prompts are part of the systems that use them: do not edit a prompt a frozen config uses; add a new name instead.
"""
LANG_NAMES = {"de": "German", "fr": "French", "it": "Italian"}

SYSTEM = {
    # the exam setting; used by every benchmark run since v0 (moved here from benchmark/ssi_rag_eval.py, unchanged)
    "exam": """You are taking the Swiss federal professional examination for social insurance specialists \
(Berufsprüfung Sozialversicherungs-Fachfrau/-mann mit eidg. Fachausweis / brevet fédéral de spécialiste en \
assurances sociales). Answer according to Swiss law and practice in force in {as_of}. Answer in {language}, the \
language of the question. Answer like a strong candidate: precise, with calculations shown and the legal basis \
(article, paragraph, act) where relevant.""",
}
# exam + a hard rule to look up every cited article with the opencaselaw MCP tools (get_law, search_laws,
# search_practice); for systems with that server
SYSTEM["exam-cite-check"] = SYSTEM["exam"] + """

Rule: every article you cite must be looked up first. Before your answer cites any article, paragraph or annex item \
of an act or ordinance, call get_law for it (abbreviation and article, as_of="{as_of}-01-01" for the law in force at \
the exam date). This applies to every article, including ones you are sure about. Cite only what the retrieved text \
supports. If the text does not support your point, do not cite that article: search for the right provision \
(search_laws for statutes, search_practice for administrative practice such as Wegleitungen and Kreisschreiben), \
look it up, and cite that instead. Amounts, rates and limits must come from a retrieved text (law, ordinance or \
directive). Never cite an article you have not retrieved in this answer."""


def system(name: str | None, question) -> str:
    if not name:
        return ""
    return SYSTEM[name].format(as_of=question.as_of, language=LANG_NAMES[question.lang])
