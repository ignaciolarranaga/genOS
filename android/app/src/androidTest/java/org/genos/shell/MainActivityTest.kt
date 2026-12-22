package org.genos.shell

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.assertTextEquals
import org.junit.Rule
import org.junit.Test

class MainActivityTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<MainActivity>()

    @Test
    fun shellOpensAndShowsPlaceholder() {
        composeRule.onNodeWithTag("shell-title").assertIsDisplayed().assertTextEquals("genOS")
        composeRule.onNodeWithTag("shell-subtitle").assertIsDisplayed()
    }
}
