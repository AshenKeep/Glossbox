# Browsing

- **Web interface** (light and dark, works on phones):
  - A **library switcher** in the top bar. Opening Glossbox (or clicking the
    logo) shows the **Home** of the library you used last; picking a library
    from the switcher goes back to the view you used last there.
  - Seven ways to browse, chosen per library under **Admin → Libraries**;
    readers switch between them with tabs:

    | View | What you see |
    |---|---|
    | **Home** (default) | Shelves of covers, each scrolling sideways (arrows, or swipe): **Continue reading** (started, not finished), **Continue series** (the next unread issue of each series or title you've finished an issue of), **Recently added**, **Recent series** (series and titles that just got new issues, with a count), **Discover** (random issues you haven't opened) and **Read again** (finished). About 20 covers each, sized to the window; click a shelf's title for the whole list (up to 200). Empty shelves are left out. Admins pick the shelves per library (**Admin → Libraries → Home shelves**). The reading shelves are each person's own |
    | **Folders** | The folders exactly as they are laid out on your drive, for example Time → 2020 → each issue |
    | **Titles** | Issues grouped by the title stored inside each file, then by year. Issues saved in the wrong folder still show up under the right title |
    | **Series folders** | Every folder that holds issues becomes its own series, however deep it sits. A year folder shows on its own, for example “2020” |
    | **Publishers** | Pick a publisher, then one of its titles, then a year |
    | **Years** | Pick a year to see everything released that year |
    | **All issues** | Every issue in the library in one big grid |

  - **Sorting:** comic issues go by issue number when the files have numbers
    that don't repeat, otherwise by release date, oldest first. Magazine
    issues go newest first. Grids of titles, folders or years go by release
    date, newest first. The **Sort** dropdown also offers volume then issue
    number, the title stored in the file, file or folder name, publisher,
    page count and recently added.
  - **Your sort choice is remembered per folder** (and per title, publisher
    or year), in your browser. The top of a library has its own choice: A–Z
    there doesn't change the inside of a magazine. A folder you haven't set
    follows the nearest folder above it that you have set (so sorting Time
    oldest first also sorts its year folders and issues), and otherwise the
    defaults above.
  - **Folder path and Back:** the path at the top of every folder (each part
    clickable, the current folder in bold) and a **← Back** button that goes
    up one folder.
  - **Filters:** narrow any view by publisher, year, genre, tag, story arc,
    character, writer, artist (penciller, inker, colourist or cover artist)
    or status (reads fine / worth a look / unreadable). Active filters show
    as chips you can remove, and stay on while you move between folders,
    views and pages. A filter only appears when the library has values for
    it. Clicking a writer, character, publisher and so on in an issue's
    details shows everything with that value.
  - Admins choose per library which views, sort options and filters are
    offered (**Admin → Libraries → Sort options and filters**). Magazine
    libraries start with publisher, year, tag, writer and status filters;
    comic libraries with all of them.
  - **Folder previews:** a folder uses `folder.jpg` / `cover.jpg` /
    `poster.jpg` (or `.png`) if present, otherwise the newest issue's cover.
    Wide or square pictures, such as publisher logos, are shown whole on a
    cover-shaped card in their own background colour instead of being cropped.
    The **⋮** button on a folder tile (on hover; always shown on touch
    screens) opens a picker for that folder:
    - **Choose:** Automatic, latest cover, first cover, a **collage** of the
      four newest covers, or any one issue's cover.
    - **Search:** covers from the metadata sites, or **publisher logos**
      (Wikidata, and Comic Vine with a key). **Google Images ↗** opens Google
      in a new tab with the folder name filled in (Google has no image search
      Glossbox can use directly); copy a picture's address from there.
    - **Link or upload:** paste a picture's address, or upload one from your
      computer or phone.

    Chosen pictures are kept in `config/art` (the library is never written
    to) and are included in backups. Pictures are checked and stored as JPEG
    (up to 20 MB in). Links to this server or your local network are refused,
    so a pasted link can't reach the NAS or router.
  - **Issue covers** show their number in the top corner (`#12`; magazines
    show the month, `May 12`). Hovering over a cover shows:
    - a circle (top left) to **select** it,
    - a pencil (top right) that opens the **Edit** tab,
    - a **Read** button in the middle (files that can be read),
    - the file type (bottom left) and a **⋮ menu** (bottom right) with
      Details, Edit, Match, Read, Download and Select.

    Folder tiles keep their count in the top corner, and their ⋮ (change the
    preview) is bottom right. On a phone or tablet the circle and ⋮ are
    always shown.
  - **Selecting several issues:** click the circles (Shift-click selects a
    range). While anything is selected, clicking a cover selects it instead of
    opening it, and a bar across the top offers:
    - **Select all on this page**,
    - **Edit together:** set the series, volume, year, publisher, imprint,
      format, age rating or language on all of them, and add names and tags
      (or replace them). Only what you fill in changes,
    - **Match:** put them at the front of the matcher queue,
    - **Download:** one zip of the original files, made while it downloads,
    - **Mark read** / **Mark unread** (see [Users and sign-in](Users-and-Sign-in)).

    Up to 500 issues at a time, on the page you're on. Esc or ✕ clears the
    selection. Deleting files comes later, with file management (see the
    [Roadmap](Roadmap)).
  - **Clicking an issue opens its details in a pop-up** over the grid. Close
    it with the X, Esc, a click outside or the browser's Back button; you stay
    where you were. ‹ › (or the arrow keys) step through the issues on the
    page. The address holds `?item=`, so the link can be shared or refreshed.
    The pop-up (and an issue's own page) has tabs:
    - **Details:** cover, details, any warning or error, **Read**, **Download**.
    - **Edit:** change the title, series, issue, dates, publisher, summary,
      creators, characters and more. Names and tags are chips: type one and
      press Enter (or a comma), × removes it, Backspace in an empty box removes
      the last. What you type wins over the file and online matches and stays
      after rescans; fields you didn't change keep following the file and
      matches. Empty a field to drop your edit, or **Undo all my edits**.
      **Save** keeps the pop-up open; **Save & Close** closes it.
      **Quick Match** puts the issue at the front of the matcher queue (the
      result shows on the Match tab, or in the review list); **Re-scan**
      reads the file again now.
    - **Cover:** use a different cover: upload one, paste a link, or search the
      metadata sites (or Google Images). **Use the file's own cover** goes
      back. The file itself is never changed.
    - **Match:** search the metadata sites and pick a result, all inside the
      pop-up (see [Online metadata](Online-Metadata)).
