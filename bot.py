import logging
import math
import re
import io
import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.ext import ApplicationBuilder, ContextTypes, MessageHandler, CallbackQueryHandler, filters

# Enable logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# Store last generated calculation per user to allow file exporting
USER_LAST_RECIPE = {}

# Common Molecular Weights database (g/mol)
COMMON_MW = {
    "nacl": 58.44,
    "glucose": 180.16,
    "tris": 121.14,
    "edta": 292.24,
    "tris-hcl": 157.6,
    "sds": 288.38
}

# Standard laboratory solutions database (per 1 Liter)
STANDARD_SOLUTIONS = {
    "lb broth": {
        "name": "LB Broth (Luria-Bertani)",
        "base_volume": 1000.0,
        "ingredients": [
            ("Tryptone", 10.0, "g"),
            ("Yeast Extract", 5.0, "g"),
            ("NaCl", 10.0, "g"),
            ("Distilled Water", 1000.0, "mL (adjust to final volume)")
        ]
    },
    "lb agar": {
        "name": "LB Agar Plates Medium",
        "base_volume": 1000.0,
        "ingredients": [
            ("Tryptone", 10.0, "g"),
            ("Yeast Extract", 5.0, "g"),
            ("NaCl", 10.0, "g"),
            ("Agar", 15.0, "g"),
            ("Distilled Water", 1000.0, "mL (autoclave to dissolve)")
        ]
    },
    "pbs": {
        "name": "1X Phosphate-Buffered Saline (PBS)",
        "base_volume": 1000.0,
        "ingredients": [
            ("NaCl", 8.0, "g"),
            ("KCl", 0.2, "g"),
            ("Na2HPO4", 1.44, "g"),
            ("KH2PO4", 0.24, "g"),
            ("Distilled Water", 800.0, "mL (adjust pH to 7.4, then top up to 1L)")
        ]
    },
    "tae": {
        "name": "50X TAE Buffer (Stock)",
        "base_volume": 1000.0,
        "ingredients": [
            ("Tris base", 242.0, "g"),
            ("Glacial acetic acid", 57.1, "mL"),
            ("0.5M EDTA (pH 8.0)", 100.0, "mL"),
            ("Distilled Water", "to 1000", "mL")
        ]
    }
}

# Helper function to fetch papers and DOIs dynamically
async def fetch_papers_for_query(query_term: str, max_results: int = 1) -> str:
    url = f"https://api.crossref.org/works?query={query_term}&rows={max_results}"
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(url, timeout=5.0)
            data = response.json()
            items = data.get("message", {}).get("items", [])
            if not items:
                return ""
            
            paper_text = "\n\n📚 *Related Literature & DOI:*\n"
            for item in items:
                title = item.get("title", ["No Title"])[0]
                doi = item.get("DOI", "N/A")
                paper_text += f"• *{title}*\n  🔗 https://doi.org/{doi}\n"
            return paper_text
    except Exception as e:
        logger.error(f"Error fetching automatic literature: {e}")
        return ""

# Start / Help menu handler
async def send_start_menu(update: Update):
    keyboard = [
        [InlineKeyboardButton("🧪 Common Media (LB, PBS)", callback_data="menu_media")],
        [InlineKeyboardButton("⚖️ Molarity & Grams Calculator", callback_data="menu_molarity")],
        [InlineKeyboardButton("📚 Search Research Papers & DOIs", callback_data="menu_papers")],
        [InlineKeyboardButton("🔄 Centrifuge RPM ⇄ g-Force", callback_data="menu_centrifuge")],
        [InlineKeyboardButton("🧬 Primer Resuspension", callback_data="menu_primer")],
        [InlineKeyboardButton("📄 Export Last Protocol to File", callback_data="menu_export")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    welcome_message = (
        "🧬 *Welcome to the Advanced Biotech Measurements Bot!*\n\n"
        "• Type `/papers [topic]` to search literature.\n"
        "• Type calculations naturally (e.g., `50 ml of 0.5M NaCl`, `lb broth`).\n"
        "• Type `/export` to download your last protocol as a text file."
    )
    if update.message:
        await update.message.reply_text(welcome_message, reply_markup=reply_markup, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.edit_text(welcome_message, reply_markup=reply_markup, parse_mode="Markdown")

# Inline button click handler
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == "menu_media":
        await query.message.reply_text("🧪 Type any media name or volume, e.g., `lb broth`, `pbs`, `tae`", parse_mode="Markdown")
    elif query.data == "menu_molarity":
        await query.message.reply_text("⚖️ Format: `/molarity [Molarity] [Volume_mL] [MolecularWeight]`\nExample: `/molarity 0.5 250 58.44`", parse_mode="Markdown")
    elif query.data == "menu_papers":
        await query.message.reply_text("📚 Format: `/papers [search term]`\nExample: `/papers CRISPR`", parse_mode="Markdown")
    elif query.data == "menu_centrifuge":
        await query.message.reply_text("🔄 Format: `/centrifuge [RPM] [Radius_cm]`\nExample: `/centrifuge 4000 8`", parse_mode="Markdown")
    elif query.data == "menu_primer":
        await query.message.reply_text("🧬 Format: `/primer [Nmol_amount]`\nExample: `/primer 35.5`", parse_mode="Markdown")
    elif query.data == "menu_export":
        user_id = query.from_user.id
        if user_id in USER_LAST_RECIPE:
            recipe_content = USER_LAST_RECIPE[user_id]
            bio = io.BytesIO(recipe_content.encode("utf-8"))
            bio.name = "lab_protocol.txt"
            await query.message.reply_document(document=InputFile(bio), caption="📄 Here is your exported lab protocol file.")
        else:
            await query.message.reply_text("⚠️ No recent calculations found to export. Try making a calculation or recipe lookup first!")

# Master Message & Command Router
async def master_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    text_raw = update.message.text.strip()
    text_lower = text_raw.lower()
    user_id = update.message.from_user.id

    # 1. Check for /start or /help
    if text_lower.startswith("/start") or text_lower.startswith("/help"):
        await send_start_menu(update)
        return

    # 2. Check for /export command
    if text_lower.startswith("/export"):
        if user_id in USER_LAST_RECIPE:
            recipe_content = USER_LAST_RECIPE[user_id]
            bio = io.BytesIO(recipe_content.encode("utf-8"))
            bio.name = "lab_protocol.txt"
            await update.message.reply_document(document=InputFile(bio), caption="📄 Here is your exported lab protocol file.")
        else:
            await update.message.reply_text("⚠️ No recent calculations found to export. Try searching a recipe or calculation first!")
        return

    # 3. Check for /papers search command
    if text_lower.startswith("/papers"):
        parts = text_raw.split(maxsplit=1)
        query_terms = parts[1] if len(parts) > 1 else ""

        if not query_terms:
            await update.message.reply_text("⚠️ Please provide a search term.\nExample: `/papers CRISPR`", parse_mode="Markdown")
            return

        await update.message.reply_text(f"🔍 Searching literature for: *{query_terms}*...", parse_mode="Markdown")
        url = f"https://api.crossref.org/works?query={query_terms}&rows=3"
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(url, timeout=10.0)
                data = response.json()
                items = data.get("message", {}).get("items", [])
                if not items:
                    await update.message.reply_text(f"❌ No research papers found for '{query_terms}'.")
                    return

                result_text = f"📚 *Top Research Papers for '{query_terms}':*\n\n"
                for i, item in enumerate(items, 1):
                    title = item.get("title", ["No Title"])[0]
                    doi = item.get("DOI", "N/A")
                    result_text += f"*{i}. {title}*\n🔗 https://doi.org/{doi}\n\n"

                await update.message.reply_text(result_text, parse_mode="Markdown", disable_web_page_preview=True)
        except Exception as e:
            logger.error(f"Error: {e}")
            await update.message.reply_text("⚠️ An error occurred while fetching research papers.")
        return

    # 4. Check for /molarity command
    if text_lower.startswith("/molarity"):
        args = text_raw.split()[1:]
        if len(args) < 3:
            await update.message.reply_text("⚠️ Usage format: `/molarity [Molarity] [Volume_mL] [MolecularWeight]`", parse_mode="Markdown")
            return
        try:
            molarity, volume_ml, mw = float(args[0]), float(args[1]), float(args[2])
            grams = (molarity * volume_ml * mw) / 1000.0
            paper_info = await fetch_papers_for_query("molarity buffer preparation protocol")
            response = (
                f"⚖️ Molarity Calculation Results:\n\n"
                f"• Target Molarity: {molarity} M\n"
                f"• Target Volume: {volume_ml} mL\n"
                f"• Molecular Weight: {mw} g/mol\n\n"
                f"• Required Mass to Weigh: {grams:.3f} grams"
                f"{paper_info.replace('*', '').replace('`', '').replace('🔗 ', '')}"
            )
            USER_LAST_RECIPE[user_id] = response
            await update.message.reply_text(response, parse_mode="Markdown", disable_web_page_preview=True)
        except ValueError:
            await update.message.reply_text("⚠️ Please provide valid numbers.")
        return

    # 5. Check for /centrifuge command
    if text_lower.startswith("/centrifuge"):
        args = text_raw.split()[1:]
        if len(args) < 2:
            await update.message.reply_text("⚠️ Usage format: `/centrifuge [RPM] [Radius_cm]`", parse_mode="Markdown")
            return
        try:
            rpm, radius_cm = float(args[0]), float(args[1])
            rcf = 1.118 * radius_cm * ((rpm / 1000.0) ** 2)
            paper_info = await fetch_papers_for_query("centrifugation protocol cell separation")
            response = (
                f"🔄 Centrifuge Conversion Results:\n\n"
                f"• Speed: {rpm:,.0f} RPM\n"
                f"• Rotor Radius: {radius_cm} cm\n\n"
                f"• Calculated g-Force (RCF): {rcf:,.1f} x g"
                f"{paper_info.replace('*', '').replace('`', '').replace('🔗 ', '')}"
            )
            USER_LAST_RECIPE[user_id] = response
            await update.message.reply_text(response, parse_mode="Markdown", disable_web_page_preview=True)
        except ValueError:
            await update.message.reply_text("⚠️ Please provide valid numbers.")
        return

    # 6. Check for /primer command
    if text_lower.startswith("/primer"):
        args = text_raw.split()[1:]
        if len(args) < 1:
            await update.message.reply_text("⚠️ Usage format: `/primer [Nmol_amount]`", parse_mode="Markdown")
            return
        try:
            nmol = float(args[0])
            volume_ul = (nmol * 1000.0) / 100.0
            paper_info = await fetch_papers_for_query("oligonucleotide resuspension PCR protocol")
            response = (
                f"🧬 Primer Resuspension Recipe:\n\n"
                f"• Oligo Yield: {nmol} nmol\n"
                f"• Target Stock Concentration: 100 µM\n\n"
                f"• Buffer to add: {volume_ul:.1f} µL"
                f"{paper_info.replace('*', '').replace('`', '').replace('🔗 ', '')}"
            )
            USER_LAST_RECIPE[user_id] = response
            await update.message.reply_text(response, parse_mode="Markdown", disable_web_page_preview=True)
        except ValueError:
            await update.message.reply_text("⚠️ Please provide a valid number.")
        return

    # 7. Natural Language: Standard Media Database (LB, PBS, TAE, etc.)
    numbers = [float(num) for num in re.findall(r"[-+]?\d*\.\d+|\d+", text_lower)]
    matched_key = None
    for key in STANDARD_SOLUTIONS.keys():
        if key in text_lower:
            matched_key = key
            break

    if matched_key:
        solution = STANDARD_SOLUTIONS[matched_key]
        base_vol = solution["base_volume"]
        target_vol = base_vol
        if numbers:
            for num in numbers:
                if num > 5:
                    target_vol = num
                    break

        scale_factor = target_vol / base_vol
        paper_info = await fetch_papers_for_query(f"{matched_key} growth media preparation protocol")

        response_lines = [f"{solution['name']} (for {target_vol} mL):\n"]
        for item, amount, unit in solution["ingredients"]:
            if isinstance(amount, (int, float)):
                scaled_amount = amount * scale_factor
                if scaled_amount >= 1:
                    response_lines.append(f"• {item}: {scaled_amount:.2f} {unit}")
                else:
                    response_lines.append(f"• {item}: {scaled_amount:.3f} {unit}")
            else:
                response_lines.append(f"• {item}: {amount} {unit}")

        full_response = "\n".join(response_lines) + paper_info.replace("*", "").replace("`", "").replace("🔗 ", "")
        USER_LAST_RECIPE[user_id] = full_response
        
        display_response = (
            f"🧪 **{solution['name']}** (for {target_vol} mL):\n\n" +
            "\n".join([f"• **{item}:** {amt * scale_factor:.2f} {u}" if isinstance(amt, (int, float)) else f"• **{item}:** {amt} {u}" for item, amt, u in solution["ingredients"]]) +
            paper_info
        )
        await update.message.reply_text(display_response, parse_mode="Markdown", disable_web_page_preview=True)
        return

    # 8. Natural Language: Ethanol
    if "ethanol" in text_lower:
        target_pct = numbers[0] if len(numbers) >= 1 else 70.0
        target_vol = numbers[1] if len(numbers) >= 2 else 100.0

        vol_95 = (target_pct * target_vol) / 95.0
        water_95 = target_vol - vol_95
        vol_100 = (target_pct * target_vol) / 100.0
        water_100 = target_vol - vol_100

        paper_info = await fetch_papers_for_query("ethanol disinfection antiseptic protocol")

        response_plain = (
            f"Ethanol Recipe for {target_vol} mL of {target_pct}%:\n\n"
            f"Option A (95% Stock):\n"
            f"- 95% Ethanol: {vol_95:.2f} mL\n"
            f"- Distilled Water: {water_95:.2f} mL\n\n"
            f"Option B (100% Absolute Stock):\n"
            f"- 100% Absolute: {vol_100:.2f} mL\n"
            f"- Distilled Water: {water_100:.2f} mL"
            f"{paper_info.replace('*', '').replace('`', '').replace('🔗 ', '')}"
        )
        USER_LAST_RECIPE[user_id] = response_plain

        display_response = (
            f"🧪 **Ethanol Recipe for {target_vol} mL of {target_pct}%:**\n\n"
            f"• **Option A (95% Stock):**\n"
            f"  - 95% Ethanol: {vol_95:.2f} mL\n"
            f"  - Distilled Water: {water_95:.2f} mL\n\n"
            f"• **Option B (100% Absolute Stock):**\n"
            f"  - 100% Absolute: {vol_100:.2f} mL\n"
            f"  - Distilled Water: {water_100:.2f} mL"
            f"{paper_info}"
        )
        await update.message.reply_text(display_response, parse_mode="Markdown", disable_web_page_preview=True)
        return

    # 9. Natural Language: Molarity Check
    if "m" in text_lower or "molar" in text_lower:
        mw = 58.44
        for chem, val in COMMON_MW.items():
            if chem in text_lower:
                mw = val
                break
        
        if len(numbers) >= 2:
            vol = max(numbers)
            molarity = min(numbers)
            grams = (molarity * vol * mw) / 1000.0
            paper_info = await fetch_papers_for_query("buffer preparation chemistry protocol")
            
            response_plain = (
                f"Auto-Calculated Molarity Recipe:\n\n"
                f"• Target Volume: {vol} mL\n"
                f"• Target Molarity: {molarity} M\n"
                f"• Molecular Weight: {mw} g/mol\n\n"
                f"• Required Mass to Weigh: {grams:.3f} grams"
                f"{paper_info.replace('*', '').replace('`', '').replace('🔗 ', '')}"
            )
            USER_LAST_RECIPE[user_id] = response_plain

            display_response = (
                f"⚖️ *Auto-Calculated Molarity Recipe:*\n\n"
                f"• Target Volume: `{vol} mL`\n"
                f"• Target Molarity: `{molarity} M`\n"
                f"• Molecular Weight: `{mw} g/mol`\n\n"
                f"• 🎯 **Required Mass to Weigh:** `{grams:.3f} grams`"
                f"{paper_info}"
            )
            await update.message.reply_text(display_response, parse_mode="Markdown", disable_web_page_preview=True)
            return

    # 10. Fallback
    response = (
        f"🧪 **General Recipe Guidance for '{text_raw}':**\n"
        f"To prepare this solution, weigh out your target solute, dissolve in purified water, and fill up to your desired total volume mark."
    )
    USER_LAST_RECIPE[user_id] = response.replace("*", "").replace("`", "")
    await update.message.reply_text(response, parse_mode="Markdown")

def main():
    TOKEN = "9103733001:AAEPlLEAbgiFlZFE7z8bYHMRqea5mCrt-6M"
    application = ApplicationBuilder().token(TOKEN).build()

    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT, master_router))

    print("🤖 File-Export Biotech Bot is running...")
    application.run_polling()

if __name__ == "__main__":
    main()