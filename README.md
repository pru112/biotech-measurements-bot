Biotech Lab Bot is an open-source Telegram assistant built for researchers, students, and laboratory professionals. It bridges the gap between everyday wet-lab calculations and academic literature retrieval, allowing scientists to compute precise measurements and instantly pull related peer-reviewed DOIs directly inside their chat interface.

✨ Key Features

🧪 Solution & Media Preparation: Instantly scales recipes for standard growth media (LB Broth, LB Agar, PBS, TAE) and calculates mass required for custom molar solutions.

🧬 Molecular Biology Calculators:
PCR Master Mix: Computes reagent volumes with a built-in 10% overage buffer.
DNA Ligation: Calculates precise insert-to-vector mass ratios based on base pair sizes.
Nucleic Acid Quantification: Determines dsDNA/RNA concentrations and purity ratios ($A_{260}/A_{280}$) from spectrophotometer absorbance values.
Primer Resuspension: Calculates buffer volumes needed for standard $100\ \mu\text{M}$ stock concentrations from nmol yields.

🧫 Microbiology & Cell Culture:
Hemocytometer Cell Counting: Computes viable cell concentrations and total yields.
Serial Dilutions: Maps out multi-step dilution cascades and transfer volumes.
Centrifuge Conversions: Instantly converts between RPM and $g$-force (RCF) based on rotor radius.

📚 Automated Literature Integration: Queries the official Crossref API dynamically during calculations to append top matching research papers and direct DOI links.

📄 Protocol Exporting: Generates and sends downloadable .txt files of the user's latest calculation history for physical lab notebooks or printing.

🧠 Smart NLP & Command Routing: Powered by a master message router supporting both explicit slash commands (/molarity, /mastermix, /papers, etc.) and natural language parsing (e.g., 50 ml of 0.5M NaCl).

🛠️ Tech Stack
Language: Python 3.10+
Framework: python-telegram-bot (v20+)
Networking: httpx (Asynchronous Crossref API client)
Data Management: In-memory context and buffer handling (io)
