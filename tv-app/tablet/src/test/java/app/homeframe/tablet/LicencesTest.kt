package app.homeframe.tablet

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The licences screen reads the committed asset (scripts/third-party-notices.py apps). */
class LicencesTest {
    private val rows = Licences.rows(File("src/main/assets/${Licences.ASSET}").readText())

    @Test fun listsWhatTheAppShipsWithTheirLicences() {
        val item = rows.first { it.kind == Licences.Kind.ITEM && it.text.startsWith("Ava (Android Voice Assistant)") }
        assertTrue(item.sub, item.sub.startsWith("Apache-2.0"))
        assertTrue(rows.count { it.kind == Licences.Kind.ITEM } > 20)
    }

    @Test fun carriesTheLicenceTextsAndTheProjectsOwn() {
        assertEquals(Licences.Kind.TITLE, rows.first().kind)
        assertTrue(rows.any { it.kind == Licences.Kind.HEADING && it.text == "Apache-2.0" })
        assertTrue(rows.any { it.kind == Licences.Kind.BODY && it.text.contains("TERMS AND CONDITIONS FOR USE") })
        assertTrue(rows.any { it.kind == Licences.Kind.BODY && it.text.contains("2026 The Homeframe contributors") })
    }

    @Test fun anEmptyDocumentIsJustTheTitle() {
        assertEquals(listOf(Licences.Row(Licences.Kind.TITLE, "Open-source licenses")), Licences.rows("{}"))
    }
}
