# Web reader

- **Web reader** for PDFs and comic archives:
  - Modes: single page, two-page spread, vertical scroll. In a spread the
    cover and any wide page (a double-page scan) show on their own, and a
    pair never runs off the screen. Fit screen, fit width or fit height.
    Left-to-right or right-to-left.
  - **Zoom:** − / + buttons (click the percentage to reset), the `+` `-` `0`
    keys, Ctrl + mouse wheel or trackpad pinch, double-click or double-tap a
    spot, or pinch on a touch screen. Zoomed pages are fetched at a higher
    resolution so small text stays sharp. Scroll bars appear whenever the page
    is bigger than the window, and you can drag the page to move around. The
    zoom stays as you turn pages.
  - Keys: arrows turn pages; Page Up/Down and Space scroll a big page first,
    then turn; Home/End; `1` `2` `3` modes; `F` fit; `R` direction; Enter full
    screen; Esc back. On touch screens, tap the left or right third to turn
    pages and the middle to show or hide the controls (while zoomed in, a tap
    only shows or hides the controls).
  - **Rotate:** the ⟳ menu (or `T`) turns the page on screen 90° clockwise;
    **Rotate all pages** (or `Shift`+`T`) turns every page, for an issue
    scanned sideways; **Reset rotation** undoes it. The server turns the
    image, so a rotated page fits the screen properly. Rotations are
    remembered per issue in your browser.
  - The ← button (and Esc) take you back to where you opened the issue, with
    its pop-up open.
  - Pages are prepared on the server as JPEGs sized to your screen and cached
    in `config/cache/pages` (`GLOSSBOX_PAGE_CACHE_MB`). A damaged page shows a
    placeholder; the rest of the issue still reads.
  - Mode, fit and direction are remembered in your browser. **Reading
    position is saved per person** and the reader opens where you stopped
    (see [Users and sign-in](Users-and-Sign-in)).
