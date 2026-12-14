# Einstieg auf Deutsch

Resolve unterstützt eine deutsche Oberfläche, Meldungen, lokale Datums- und Zahlenformate, deutschsprachige Ticketantworten, CSV-Eingaben und Berichtsexporte. Englisch, Persisch, Niederländisch und Japanisch sind ebenfalls auswählbar.

Verwenden Sie die vorhandene [lokale Installation](../operator-workspace.md), lassen Sie den Modellzugriff deaktiviert und aktivieren Sie für die kostenlose Demo die direkte Ausführung. Dafür sind keine kostenpflichtigen Modellaufrufe oder Hostingdienste erforderlich.

```bash
python manage.py migrate --noinput
python manage.py prepare_self_pilot --language de --credentials-file artifacts/self-pilot-de.json
python manage.py runserver 127.0.0.1:8001
```

Öffnen Sie `http://127.0.0.1:8001/?lang=de` und geben Sie das lokal erstellte Token ein. Teilen Sie es nicht im Chat oder in einer URL und speichern Sie es nicht in Git. Wählen Sie einen neuen Dateinamen, wenn die Ausgabedatei bereits existiert.

1. Öffnen Sie den Selbsttest und wählen Sie **Aktuelle Belege erfassen**. Prüfen Sie die fehlende Betragsspalte.
2. Laden Sie das korrigierte Beispiel herunter, wählen Sie **Deutsch** als **CSV-Format** und laden Sie die Datei hoch.
3. Prüfen Sie **Bericht serverseitig verifiziert**: drei Zeilen, Gesamtbetrag **30,00**. Die ursprüngliche Eingabe bleibt im Verlauf.
4. Speichern Sie eine Prüfung mit eigener Zusammenfassung und Begründung. Ein Antwortentwurf wird nicht an den Kunden gesendet.
5. Laden Sie den aktuellen Feedbackstand und halten Sie Ihre tatsächliche Erfahrung fest. Wählen Sie bei Problemen **Ich kam nicht weiter**.

```csv
datensatz_id;kategorie;betrag
buch_1;Bücher;12,50
buch_2;Bücher;7,50
werkzeug_1;Werkzeuge;10,00
```

Oberflächensprache, Ticketsprache und CSV-Format sind unabhängig. Ein Sprachwechsel erhält Entwürfe und ausgewählte Dateien. Tausendertrennzeichen sind nicht erlaubt. Bei Komma als CSV-Trennzeichen müssen Dezimalkommawerte in Anführungszeichen stehen. Technische API-Schlüssel und JSON-Beträge bleiben unverändert. Lesen Sie den [vollständigen Vertrag](../multilingual-support.md) und die [Validierung](../multilingual-validation.md). Tests ohne kostenpflichtiges Modell belegen keine Qualität realer Modellantworten.
