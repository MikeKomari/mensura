# Source and licence

- **Dataset:** Banking77, test split (`banking_data/test.csv`), from <https://github.com/PolyAI-LDN/task-specific-datasets>.
- **Paper:** Casanueva, I., Temčinas, T., Gerz, D., Henderson, M., Vulić, I. (2020). *Efficient Intent Detection with Dual Sentence Encoders.* Proceedings of the 2nd Workshop on NLP for ConvAI.
- **Licence:** Creative Commons Attribution 4.0 International (CC BY 4.0), as stated in the repository's README and LICENSE file. Redistribution and adaptation are allowed with attribution; this file is the attribution.
- **Changes made:** 10 of the 77 intents kept; 5 messages per intent picked with a fixed seed; messages wrapped as `{"message": ...}`; tags and `critical` flags added. Messages themselves are unchanged.
- **Pinned source:** SHA-256 `d12d6e3bc4c3103966ae786dc435913c0c563dfa328f5a3646d0e62cfeeb474d` of `test.csv`. Rebuild with `uv run python scripts/build_banking77_suite.py`; the script refuses a file with a different checksum.
- **Personal data:** none. The messages are short synthetic-style banking queries with no names or numbers identifying people.
- **Known limitation:** the gold labels are the dataset's. Some messages are ambiguous between near-neighbour intents (for example `card_arrival` vs. `card_delivery_estimate`); these are kept as-is, because changing gold labels after seeing model output would bias the suite.
