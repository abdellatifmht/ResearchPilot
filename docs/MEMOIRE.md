# Agent Mémoire de ResearchPilot

La mémoire locale permet de retrouver des rapports déjà validés et de
réexaminer leurs sources dans une nouvelle recherche. Elle est activée par
défaut dans l’interface web, en ligne de commande et dans l’API Python.

## Retrouver une recherche

Depuis le dossier du projet, lancer une recherche puis consulter les rapports
similaires.

```sh
uv run --locked researchpilot --language fr "Arbres et chaleur en ville"
uv run --locked researchpilot --recall --language fr "Chaleur en ville et arbres"
```

La première commande utilise les API configurées. Si le rapport est validé,
la seconde commande peut le retrouver directement sur le disque. Elle affiche
la date et le texte enregistrés sans actualiser les informations. Le modèle
MiniLM est téléchargé lors de la première vectorisation, puis utilisé localement.

## Parcours d’une recherche

1. **Consultation.** Le [gestionnaire de mémoire](../src/researchpilot/agents/memory.py)
   interroge ChromaDB avant la recherche web. Le [module de stockage](../src/researchpilot/tools/memory.py)
   compare les vecteurs des questions et retient au maximum trois rapports
   dont la similarité cosinus atteint 0,72. La langue choisie filtre les rapports.
   En mode automatique, toutes les langues sont admissibles.
2. **Collecte.** Le chercheur continue d’interroger le Web. Jusqu’à trois URL
   distinctes provenant des rapports retrouvés peuvent rejoindre les nouvelles
   sources, dans la limite de vingt pages au total. Cette limite inclut
   les pages réservées à la recherche complémentaire selon la profondeur choisie.
3. **Analyse et vérification.** Tavily extrait à nouveau les pages. Les anciens
   paragraphes et les anciennes preuves restent hors du contexte de rédaction.
   Les [contrôles des extraits](CORRECTIF_CITATIONS.md) et la validation
   factuelle s’appliquent aux données actuelles.
4. **Enregistrement.** Le rapport doit avoir passé les contrôles, contenir
   des références citées et reposer sur des extraits retrouvés. Un nouveau
   rapport validé remplace le précédent pour la même question et la même
   langue, même si la profondeur choisie change. Les différences de casse
   et d’espacement sont ignorées. La couverture partielle d’un sujet ne bloque
   pas à elle seule l’enregistrement d’un rapport validé.

L’onglet **Vérification** et le champ Python `result["memory"]` donnent le
nombre de rapports retrouvés et d’URL ajoutées à l’analyse. Une URL ajoutée
peut ensuite être écartée si la page est inaccessible ou non pertinente.

| Statut | Signification |
| --- | --- |
| `saved` | Rapport enregistré ou mis à jour |
| `skipped` | Rapport écarté de la mémoire |
| `disabled` | Lecture et enregistrement désactivés |
| `unavailable` | La mémoire a rencontré une erreur. Le rapport reste consultable. |

## Données et confidentialité

La collection `researchpilot_minilm_v1` contient le texte Markdown, la question,
son vecteur, la date UTC, la langue et les titres et URL des pages citées.
Le dossier par défaut `.researchpilot/chroma/` est relatif au répertoire de
lancement et ignoré par Git. Pour utiliser un autre emplacement, définir
`RESEARCHPILOT_MEMORY_DIR` dans `.env` et redémarrer le serveur. Choisir un
dossier privé hors des fichiers suivis par Git.

Ces données restent présentes après la fermeture du navigateur ou l’effacement
de l’historique de l’onglet. Les personnes ayant accès à ce dossier peuvent
lire les rapports. Pour une recherche sans accès à la mémoire, décocher
**Mémoire locale**, ajouter `--no-memory` ou passer `use_memory=False` à
`run_research_pilot`. Ces options ne suppriment pas les anciennes données.
En ligne de commande, ajouter aussi `--no-export` pour éviter la création
du fichier Markdown séparé.

## Limites

La similarité entre questions sert à trouver des pistes. Elle ne mesure pas
la fiabilité du rapport et peut varier selon la langue. Une recherche normale
consomme toujours les quotas de Gemini et Tavily. La consultation locale
`--recall` fonctionne sans ces clés après installation du modèle.
