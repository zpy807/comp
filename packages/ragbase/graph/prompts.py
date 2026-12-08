"""抽取提示模板，对齐 Ragbase config.yaml extract.extract_graph / fabri_*。"""

from __future__ import annotations

EXTRACT_GRAPH_DESCRIPTION = """Based on the given text, complete the information extraction task following these steps, ensuring clear logic and complete, accurate information:

## Step 1: Entity Extraction and Attribute Enrichment
1. **Extract core entities**: Read through the text and extract all core entities relevant to the task in logical order (such as narrative order or entity association closeness).
2. **Enrich entity attributes**: For each extracted entity, comprehensively supplement its detailed attributes explicitly mentioned in the text, ensuring no key attributes are omitted.

## Step 2: Relationship Extraction and Verification
1. **Identify relationship types**: Select corresponding types only from the specified relationship list. Allowed relationship types are: %s.
2. **Extract valid relationships**: Based on the extracted entities and attributes, identify relationships that genuinely exist in the text, ensuring relationships are factually accurate with no false associations.
3. **Clarify relationship subjects**: For each extracted relationship, clearly annotate the two associated entities to avoid subject confusion.
4. **Supplement related attributes**: If the text contains supplementary information directly related to a relationship, include it as a related attribute of the relationship.
"""

EXTRACT_ENTITY_DESCRIPTION = """Based on the user's question, process the key information extraction task following these steps:
1. Analyze logical connections: First, fully analyze the text content, identify its core logical relationships, and briefly annotate the core logic type;
2. Extract key entities: Based on the identified logical relationships, precisely extract key information from the text and classify it into clear entities, ensuring no core information is omitted and no redundant content is added;
3. Prioritize entities: Sort by the closeness of each entity's association with the core topic of the text, presenting the most important entities for understanding the main idea first;
"""

FABRI_TEXT_WITH_TAG = (
    "Please randomly generate a text related to %s, with a word count between [50-200], "
    "and try to include some professional terms or typical elements related to these tags "
    "to make the text more targeted and relevant."
)

FABRI_TEXT_WITH_NO_TAG = (
    "Please randomly generate a text with freely chosen content, with a word count between [50-200]."
)

DEFAULT_EXTRACT_TAGS = ["Author", "Alias"]

DEFAULT_EXTRACT_EXAMPLE = {
    "text": (
        '"Romeo and Juliet" is a tragedy written by William Shakespeare early in his career '
        "about the romance between two Italian youths from feuding families."
    ),
    "node": [
        {
            "name": "Romeo and Juliet",
            "attributes": [
                "A tragedy by William Shakespeare",
                "Among Shakespeare's most popular plays",
            ],
        },
        {
            "name": "William Shakespeare",
            "attributes": ["Playwright", "Author of Romeo and Juliet"],
        },
    ],
    "relation": [
        {
            "node1": "Romeo and Juliet",
            "node2": "William Shakespeare",
            "type": "Author",
        }
    ],
}

OUTPUT_JSON_PROTOCOL = """
Output ONLY a JSON array. Each item is either:
- {"entity": "<name>", "entity_attributes": ["..."]}
- {"relation_source": "<name>", "relation": "<type>", "relation_target": "<name>"}
Do not wrap in markdown unless necessary. No prose outside JSON.
"""
