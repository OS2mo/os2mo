# Bi-temporalitet

Næsten alle objekter i MO er _bi-temporale_.

I et _temporalt_ system har hver ændring et start- og slut-tidspunkt. Dette
kalder vi for _gyldigheden_ eller _virkningen_ (_validity_ på engelsk).

Udover gyldigheden gemmer MO også tidspunktet for _hvornår_ ændringen blev
udført. Dette kalder vi for registreringstidspunktet.

Hvis vi idag laver en ændring som gælder hele 2030, har *registreringen* de tre
tidspunkter:

| felt                   | værdi              |
|------------------------|--------------------|
| registreringstidspunkt | i dag              |
| gyldighed, start       | 1. januar 2030     |
| gyldighed, slut        | 31. december 2030  |

Det betyder at man kan svare på spørgsmål som "I marts 2023, hvordan troede vi
at afdeling X ville komme til at se ud i juni 2023?".

Ofte, behøver du ikke at tænke over dette, men det er vigtigt at forstå når man
kigger i [audit loggen](../features/audit-log.md) eller planlægger større
integrationsarbejde.
