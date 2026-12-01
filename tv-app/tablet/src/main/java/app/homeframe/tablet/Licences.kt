package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * The "Open-source licenses" screen's content: assets/licences.json, written by
 * scripts/third-party-notices.py apps from the same inventory as
 * THIRD_PARTY_NOTICES.md (docs/LICENSING.md, M3). Pure, so a unit test reads the
 * committed asset. The screen shows [rows] top to bottom.
 */
object Licences {
    const val ASSET = "licences.json"

    enum class Kind { TITLE, HEADING, ITEM, BODY }

    /** One line of the screen: an [Kind.ITEM] has its license, copyright and source in [sub]. */
    data class Row(val kind: Kind, val text: String, val sub: String = "")

    fun rows(json: String): List<Row> {
        val doc = Json.parseToJsonElement(json).jsonObject
        val project = doc["project"]?.jsonObject
        val out = mutableListOf(Row(Kind.TITLE, "Open-source licenses"))
        if (project != null) {
            out += Row(Kind.BODY, "Homeframe is open source under the ${project.str("licence")} license. " +
                "It includes the software, fonts, sounds and models below, each under its own license.")
        }
        for (s in doc.list("sections")) {
            val sec = s.jsonObject
            out += Row(Kind.HEADING, sec.str("title"))
            for (i in sec.list("items")) {
                val o = i.jsonObject
                val name = listOf(o.str("name"), o.str("version")).filter { it.isNotEmpty() }.joinToString(" ")
                val sub = listOf(o.str("licence"), o.str("copyright"), o.str("url")).filter { it.isNotEmpty() }.joinToString(" · ")
                out += Row(Kind.ITEM, name, sub)
            }
        }
        for (t in doc.list("texts")) {
            val o = t.jsonObject
            out += Row(Kind.HEADING, o.str("licence"))
            out += paragraphs(o.str("text"))
        }
        if (project != null) {
            out += Row(Kind.HEADING, "Homeframe (${project.str("licence")})")
            out += paragraphs(project.str("text"))
        }
        return out
    }

    /** A license text as paragraphs: short rows scroll and draw cheaply. */
    private fun paragraphs(text: String) = text.split(BLANK_LINE)
        .map { it.trim() }.filter { it.isNotEmpty() }.map { Row(Kind.BODY, it) }

    private val BLANK_LINE = Regex("\n\\s*\n")

    private fun JsonObject.str(key: String) = (this[key]?.jsonPrimitive?.content).orEmpty()
    private fun JsonObject.list(key: String): List<JsonElement> = this[key]?.jsonArray ?: emptyList()
}
