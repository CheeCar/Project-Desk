"""Read-only observation of an existing same-repository PR. Never creates a task binding."""
import forge
import github_connector as connector
import repo_readiness as evidence


_QUERY = """
query ProjectPullEvidence($owner:String!, $name:String!, $number:Int!) {
  viewer { login }
  repository(owner:$owner, name:$name) {
    databaseId nameWithOwner isArchived isEmpty defaultBranchRef { name }
    pullRequest(number:$number) {
      number state isDraft merged baseRefName baseRefOid headRefName headRefOid
      author { login } headRepository { nameWithOwner databaseId }
      latestOpinionatedReviews(first:50) {
        pageInfo { hasNextPage }
        nodes { state author { __typename login } commit { oid } }
      }
    }
  }
}"""


def _urls(old, number):
    slug=old["slug"].lower()
    return (f"https://github.com/{slug}/pull/{number}",f"https://api.github.com/repos/{slug}/pulls/{number}")


def _snapshot(old, number, repo, pr):
    evidence._identity(old,repo["slug"],repo["id"],repo["viewer"])
    if repo["archived"] is True:
        raise evidence._Changed("archived")
    if repo.get("empty"):
        raise evidence._Changed("empty")
    if (forge._number(pr["number"])!=number or any(pr[key].lower() not in _urls(old,number)
            for key in ("url","display_url") if key in pr)):
        raise evidence._Changed("changed")
    evidence._identity(old,pr["head_repo_full_name"],pr["head_repo_id"],old["viewer"])
    default,base,head=(evidence.branch_name(v) for v in (repo["defaultBranch"],pr["base"],pr["head"]))
    if not default or not head or not base or head==base:
        raise evidence._Changed("changed")
    state=pr["state"].lower()
    evidence._require(repo["archived"] is False and type(pr["draft"]) is bool and
                      type(pr["merged"]) is bool and state in ("open","closed","merged"))
    if pr["merged"] and state=="open" or state=="merged" and not pr["merged"]:
        raise evidence._Changed("changed")
    author=evidence._login(pr.get("user"))
    return dict(defaultBranch=default,base=base,head=head,sha=evidence._sha(pr["head_sha"]),
                baseSha=evidence._sha(pr["base_sha"]),state="merged" if pr["merged"] else state,
                draft=pr["draft"],author=author)


def _reviews(old, number, snap, reviews):
    for row in reviews:
        if "pull_request_url" in row and row["pull_request_url"].lower() not in _urls(old,number):
            raise evidence._Changed("changed")
        if "pr_number" in row and forge._number(row["pr_number"])!=number:
            raise evidence._Changed("changed")
        if "commit_id" in row and (row.get("commit") or {}).get("oid",row["commit_id"])!=row["commit_id"]:
            raise evidence._Changed("changed")
        if row.get("user") and row.get("author") and evidence._login(row["user"])!=evidence._login(row["author"]):
            raise evidence._Changed("changed")
    return evidence._opinions(old,{"login":snap["author"]},reviews,snap["sha"],number)


def _plugin(old, number):
    with evidence.plugin_reads(old) as (read,metadata):
        def snapshot():
            repo=metadata()
            evidence._identity(old,repo["slug"],repo["id"],repo["viewer"])
            if repo["archived"] or repo.get("empty"):
                raise evidence._Changed("archived" if repo["archived"] else "empty")
            info=read("github.get_pr_info",repository_full_name=old["slug"],pr_number=number)
            evidence._require(info.get("url"))
            return _snapshot(old,number,repo,info)

        def opinions():
            result=read("github.list_pull_request_reviews",repo_full_name=old["slug"],pr_number=number)
            return _reviews(old,number,snap,evidence._rows(result,"reviews"))

        snap=snapshot()
        checks=evidence._evidence(lambda: evidence._plugin_checks(read,old,snap["head"],snap["sha"],details=True))
        review=evidence._evidence(opinions)
        if snapshot()!=snap:
            raise evidence._Changed("changed")
        return snap,checks,review


def _local(old, number):
    def snapshot():
        data=evidence._graph(old,_QUERY,number=number)
        pr=data["pullRequest"]
        if pr is None:
            raise forge._problem("not-found")
        repo=dict(old,archived=data["isArchived"],defaultBranch=forge._default_branch(data),empty=data["isEmpty"])
        origin=pr["headRepository"]
        info=dict(number=pr["number"],head_repo_full_name=origin["nameWithOwner"],head_repo_id=origin["databaseId"],
                  state=pr["state"],draft=pr["isDraft"],merged=pr["merged"],user=pr["author"],base=pr["baseRefName"],
                  head=pr["headRefName"],head_sha=pr["headRefOid"],base_sha=pr["baseRefOid"])
        return _snapshot(old,number,repo,info),pr["latestOpinionatedReviews"]

    snap,_=snapshot()
    checks=evidence._evidence(evidence._local_checks,old,snap["head"],snap["sha"])
    latest,reviews=snapshot()
    if latest!=snap:
        raise evidence._Changed("changed")
    review=evidence._evidence(lambda: _reviews(old,number,snap,evidence._nodes(reviews,50)))
    return snap,checks,review


def inspect(old, number):
    # Keep the same source throughout a read. A failure cannot fall back to a
    # different account. No observation is stored in the write/watch machinery.
    plugin=old.get("source")==connector.SOURCE or not forge.auth_status()["available"]
    try:
        snap,checks,review=(_plugin if plugin else _local)(old,forge._number(number))
        result=dict(code="verified",**snap,checks=checks,review=review)
    except evidence._Changed as exc:
        result=dict(code=exc.args[0])
    except evidence._ERRORS as exc:
        result=dict(code=evidence._failure(exc))
    return dict(result,source=connector.SOURCE if plugin else "local")
