# Roadmap

1. Repo skeleton and read-only scanner (done)
2. Web UI and reader (done); logins (done): owner, admins and users,
   per-user libraries, hidden folders, age rating, download and edit limits,
   reading progress, Home shelves. Later: single sign-on (OIDC, e.g. Authentik,
   Pocket ID, Keycloak), and app passwords for reading apps
3. OPDS catalogue for Panels: browse by library, title and year, covers, downloads
4. Metadata: online lookup, editing by hand and optional `.xml` files (done);
   next: writing into the files themselves (ComicInfo.xml inside archives,
   PDF XMP, EPUB OPF)
5. Configurable naming and an organiser (rename and move files to the layout);
   with it, deleting files (also for a selection)
6. Downloads (Pressarr replacement)
7. Finer access control (by tag or title)
