package org.genos.shell

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

class ShellStatusTest {
    @Test
    fun currentStatusIsStaticPlaceholder() {
        val status = ShellStatus.current()
        assertEquals("genOS", status.title)
        assertEquals(ShellStatus.SUBTITLE, status.subtitle)
    }

    @Test
    fun placeholderDoesNotClaimModelOrCoreConnection() {
        assertFalse(ShellStatus.current().subtitle.contains("connected to", ignoreCase = true))
    }
}
