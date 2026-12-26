# Signing and VirusTotal

The build signs the exe with Azure Artifact Signing, then uploads the signed exe to
VirusTotal. It does this only on `main` and on tags that start with `v`. Until the steps
below are done, both are skipped and the build makes the unsigned exe only.

No Azure password or key is stored in GitHub. Azure trusts this repository's `signing`
environment directly.

## 1. Azure: let the build sign

Open [Azure Cloud Shell](https://shell.azure.com), choose Bash, and paste this. You need to
be allowed to create app registrations and to assign roles on the signing account.

```bash
(
set -e
ACCOUNT=$(az resource list --resource-type Microsoft.CodeSigning/codeSigningAccounts --query "[0].id" -o tsv)
[ -n "$ACCOUNT" ] || { echo "No signing account in this subscription. Pick another with: az account set -s NAME"; exit 1; }
APP=$(az ad app create --display-name "wsjtx-remote signing" --query appId -o tsv)
SP=$(az ad sp create --id "$APP" --query id -o tsv)
az ad app federated-credential create --id "$APP" --parameters '{
  "name": "github-signing",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:ckoval7@7625615/wsjtx-remote@1512844316:environment:signing",
  "audiences": ["api://AzureADTokenExchange"]
}' -o none
az role assignment create --assignee-object-id "$SP" --assignee-principal-type ServicePrincipal \
  --role "Artifact Signing Certificate Profile Signer" --scope "$ACCOUNT" -o none
echo
echo "AZURE_CLIENT_ID        $APP"
echo "AZURE_TENANT_ID        $(az account show --query tenantId -o tsv)"
echo "AZURE_SUBSCRIPTION_ID  $(az account show --query id -o tsv)"
echo "SIGNING_ENDPOINT       $(az resource show --ids "$ACCOUNT" --query properties.accountUri -o tsv)"
echo "SIGNING_ACCOUNT        ${ACCOUNT##*/}"
)
```

It uses the first signing account it finds, so check the name it prints. The numbers in
`subject` are GitHub's permanent ids for the owner and this repository. A fork needs its own.

## 2. GitHub: the `signing` environment

In [Settings > Environments](https://github.com/ckoval7/wsjtx-remote/settings/environments):

1. Make an environment called `signing`.
2. Under **Deployment branches and tags**, choose **Selected branches and tags**. Add the
   branch `main` and the tag `v*`. This stops any other branch from signing.
3. Add an environment secret `VT_API_KEY` with the API key from your
   [VirusTotal account](https://www.virustotal.com/gui/my-apikey). Without it, only the
   VirusTotal step is skipped.

## 3. GitHub: the variables

In [Settings > Secrets and variables > Actions > Variables](https://github.com/ckoval7/wsjtx-remote/settings/variables/actions),
add these repository variables. None of them is secret.

- `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `SIGNING_ENDPOINT` and
  `SIGNING_ACCOUNT`, as printed in step 1
- `SIGNING_PROFILE`, the name of your certificate profile, from the signing account's
  **Certificate profiles** page in the Azure portal. It must be a Public Trust profile.

Signing starts once `AZURE_CLIENT_ID` is set, so add that one last.

## If it fails

- **Azure login fails with "No matching federated identity record"**: compare the subject in
  the log with the one in step 1. They must be the same, character for character.
- **Signing fails with 403**: the role can take a few minutes to start working. Otherwise the
  endpoint is for another region than the account, or the account or profile name is wrong.
