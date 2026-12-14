# Starten in het Nederlands

Resolve ondersteunt een Nederlandse interface, gelokaliseerde meldingen, datums en getallen, Nederlandse ticketantwoorden, CSV-invoer en rapportexport. Engels, Perzisch, Duits en Japans blijven beschikbaar via de taalkiezer.

Gebruik de bestaande [lokale installatie](../operator-workspace.md), houd modeltoegang uitgeschakeld en schakel voor de gratis lokale demo directe uitvoering in. Er zijn geen betaalde modelaanroepen of hosting nodig.

```bash
python manage.py migrate --noinput
python manage.py prepare_self_pilot --language nl --credentials-file artifacts/self-pilot-nl.json
python manage.py runserver 127.0.0.1:8001
```

Open `http://127.0.0.1:8001/?lang=nl` en voer het lokaal aangemaakte token in. Deel het token niet in een chat of URL en commit het niet. Kies een nieuwe uitvoerbestandsnaam als het bestand al bestaat.

1. Open de zelftest en kies **Huidig bewijs verzamelen**. Bekijk de ontbrekende bedragkolom.
2. Download het gecorrigeerde voorbeeld en selecteer **Nederlands** bij **CSV-notatie**. Upload het bestand.
3. Controleer **Rapport door server geverifieerd**: drie rijen en totaalbedrag **30,00**. De oorspronkelijke invoer blijft bewaard.
4. Sla een beoordeling op met uw eigen samenvatting en reden. Een conceptantwoord wordt niet naar de klant verstuurd.
5. Laad de huidige feedbackcontext en leg uw echte ervaring vast. Kies **Ik liep vast** als afronden niet lukte.

```csv
recordnummer;categorie;bedrag
boek_1;boeken;12,50
boek_2;boeken;7,50
gereedschap_1;gereedschap;10,00
```

Interface-taal, tickettaal en CSV-notatie zijn afzonderlijke keuzes. Taalwisselingen behouden concepten en het geselecteerde bestand. Duizendtalscheiding is niet toegestaan; bij komma als CSV-scheidingsteken moet een decimaal-kommagetal tussen aanhalingstekens staan. Technische API-sleutels en JSON-bedragen blijven canoniek. Zie het [volledige contract](../multilingual-support.md) en de [validatie](../multilingual-validation.md). Tests zonder betaald model bewijzen geen kwaliteit van live modelantwoorden.
