# Arbeitsregeln für Claude Code in diesem Repo

Gilt für Sitzungen und Agenten. Die Rollen stehen in `.claude/agents/`. Das Repo ist öffentlich.

## Vor dem Push

- Gezielte Vorab-Prüfungen (Testreihen, `grep`, `py_compile`, `node --check`, `tools/i18n.py check`) müssen erfolgreich laufen. Scheitert eine, auch nur an einem falschen Pfad, wird nicht gepusht.
- Gepusht wird nur nach GRÜN eines unabhängigen Prüfers (saga-reviewer), der die Änderung nicht selbst gebaut hat. Endzahlen der Testläufe selbst abwarten.
- GRÜN ist keine Push-Freigabe für Agenten: Agenten committen und pushen nur mit ausdrücklichem Auftrag, sonst pusht die Hauptsitzung.
- Wird dasselbe Muster auf mehreren Plattformen behoben (Web, iOS, Android, Linux), erst alle Prüfungen abwarten und den Prüfern die Geschwister-Commits zum Vergleich mitgeben. Erst danach pushen.
- Commit-Identität nach jedem `commit --amend`, `rebase` oder `cherry-pick` prüfen: `git log --format='%an <%ae> | %cn <%ce>' origin/main..HEAD`. Autor und Committer sind immer die Projekt-Identität `yggdrasil-sh`, nie ein lokaler Name. `--amend` nur mit `-c user.name=… -c user.email=…`.
- Hinzugefügte Zeilen und Commit-Nachrichten auf private Namen, Hostnamen und IP-Adressen prüfen. In Tests keine echten Namen oder Adressen.

## Git

- `cherry-pick` einzeln, nie als Folge `A B C`: Ein `--abort` beim Konflikt in C setzt alles auf den Stand vor A zurück. Danach mit `git diff <geprüfter-branch> HEAD -- <ordner>` gegen die geprüften Stände vergleichen.
- Kein Force-Push. Konflikte im CHANGELOG-Abschnitt [Unveröffentlicht] beim Rebase: beide Einträge behalten.

## Aufbau

- `auth.py`, `admin.py`, `db.py`, `run.py`, `version.py` und `app.py` liegen im Hauptordner des Repos, nicht unter `saga/`. Pfade vor einer Prüfung mit `git ls-tree` oder `ls` bestätigen.
- Rollout: Push auf `main` → CI baut das Image → Autoupdate auf dem Server. Keine Deploy-Skripte von Hand.

## Agenten

- Prüfer-Aufträge enthalten konkrete Risikofragen (Datenverlust, Konto-Vermischung, weitere Wege zum selben Ziel, Reihenfolge alt/neu). Die erste Frage lautet: Ist der beschriebene Fall mit echten Clients und Versionen überhaupt erreichbar? Wenn nein, nichts bauen, sondern melden.
- Vor einem Schlussbericht prüfen, ob noch Agenten oder Hintergrund-Läufe arbeiten, und fertige beenden.
- Änderungen an der Bewertung des Gedächtnisses (`recall`) an einem Kalibriersatz prüfen, der die echte Verteilung nachbildet, einschließlich des Falls mit Dauerbrennern.
- Vor dem Versprechen einer Automatik prüfen, ob das Werkzeug sie wirklich kann (Hooks sind Shell-Befehle und können zum Beispiel kein MCP-Werkzeug aufrufen).
- Keine Paketinstallation (`dnf`, `pip`, `brew`, `npm` und Ähnliches) ohne ausdrückliches OK des Projektinhabers, auch nicht auf Testmaschinen. Fehlt ein Werkzeug: anhalten, im Bericht nennen und fragen.
