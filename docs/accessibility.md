# Accessibility verification

The selected target is WCAG 2.2 AA. Automated checks cover the sign-in screen
and dashboard at desktop and mobile widths using axe. The browser test also
activates network nodes by keyboard and exercises reduced-motion settings.
Automated checks do not establish full conformance.

## Manual review

- Navigate sign-in, run creation, negotiations, the network, analytics and
  disruption controls using Tab, Shift+Tab, Enter, Space and Escape. Confirm
  visible focus and that dialogs return focus to their trigger.
- Use a screen reader to read the network agent labels, route tables, live
  status updates and negotiation explanations. Check announcements during
  a replan and a connection interruption.
- Test at 200% and 400% zoom and on a narrow mobile screen. Confirm content
  remains available and scrollable regions can be reached by keyboard.
- Enable reduced motion and check graph transitions and status indicators.
  Review contrast in selected, disabled, error and focus states.

Record browser, assistive technology, findings, owner and retest evidence.
An independent usability session with representative operators remains due.
