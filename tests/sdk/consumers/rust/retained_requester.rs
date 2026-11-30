use serde_json::{Value, json};
use std::io;
use transit_client::internal::{hex, unhex};
use transit_client::{ClientConfig, Credential, ResourceRef};
use transit_station_sdk::{
    catalog::{Connection, Scope},
    retained::{
        Client, Cursor, Prepared, Reference, Reply, SelectOperations, SelectPublication,
        Source, SourceKind,
    },
};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let input: Value = serde_json::from_reader(io::stdin())?;
    let config = &input["config"];
    let c = &config["connection"];
    let s = &c["scope"];
    let number = |v: &Value| v.as_u64().unwrap();
    let decimal = |v: &Value| v.as_str().unwrap().parse::<u64>().unwrap();
    let string = |v: &Value| v.as_str().unwrap().to_owned();
    let digest = |v: &Value| -> [u8; 32] { unhex(&string(v), 32).unwrap().try_into().unwrap() };
    let realm = number(&s["realm"]);
    let scope = Scope::new(
        ResourceRef::new(realm, number(&s["resource"]))?,
        decimal(&s["catalog"]),
    )?;
    let mut connection =
        Connection::new(scope, number(&c["audience"]))?.with_branch(decimal(&c["branch"]))?;
    if let Some(role) = c["role"].as_u64() {
        connection = connection.with_role(role)?;
    }
    let credential = Credential::new(realm, number(&c["principal"]), string(&config["seed"]))?;
    let mut client = Client::open(
        ClientConfig::growing(string(&config["url"]))?.with_timeout(30000)?,
        credential,
        connection,
        &string(&config["result"]),
    )?;
    let out = if input["action"] == "prepare_select" {
        let ids = &input["operations"];
        let params: Vec<_> = input["parameters"].as_array().unwrap().iter().map(|v| Some(transit_station_sdk::logical::Atom::Boolean(v.as_bool().unwrap()))).collect();
        let work = client.prepare_select(
            &input["queue"].to_string(),
            &input["source"].to_string(),
            input["sql"].as_str().unwrap(),
            &params,
            SelectOperations {
                job: decimal(&ids["job"]),
                pin: decimal(&ids["pin"]),
                release: ids.get("release").and_then(|v| v.as_str()).map(|id| id.parse().unwrap()),
                append: decimal(&ids["append"]),
            },
        )?;
        let reference = work.reference();
        let [database, schema, table] = reference.authority().map(|v| v.to_string());
        let slot: Value = serde_json::from_str(&reference.saved_slot())?;
        json!({"saved":work.save(),"reference":{"slot":slot,"kind":work.reference().kind().tag(),"authority":{"database":database,"schema":schema,"table":table}}})
    } else if let Some(signed) = input["signed"].as_str() {
        match client.send(&Prepared::restore(signed)?)? {
            Reply::Running => json!({"phase":"running"}),
            Reply::Rejected => json!({"phase":"rejected"}),
            Reply::Complete => json!({"phase":"complete"}),
            Reply::Cancelled => json!({"phase":"cancelled"}),
            Reply::Page(page) => {
                let c = page.cursor;
                let s = c.source.unwrap();
                let mut commitments = Vec::new();
                for member in page.commitments.iter().flatten() {
                    commitments.push(hex(member, 32)?);
                }
                json!({"commitments":commitments,"arrowHex":hex(&page.arrow,65536)?, "count":page.rows, "total":page.total.map(|n|n.to_string()),
                    "cursor":{"index":c.index.to_string(),"rows":c.rows.to_string(),"done":c.done,
                    "previous":hex(&c.previous,32)?, "basis":hex(&s.basis,32)?, "schema":hex(&s.schema,32)?}})
            }
        }
    } else {
        let r = &input["reference"];
        let a = &r["authority"];
        let reference = Reference::new(
            &r["slot"].to_string(),
            decimal(&a["database"]),
            decimal(&a["schema"]),
            decimal(&a["table"]),
            match r["kind"].as_str().unwrap_or("table") {
                "kv" => SourceKind::Kv, "document" => SourceKind::Document, "table" => SourceKind::Table, _ => panic!("Unknown retained source kind"),
            },
        )?;
        if input["action"] == "publish_select" {
            let work = SelectPublication::restore(input["saved"].as_str().unwrap(), reference)?;
            let receipt = client.publish_select(&work)?;
            println!(
                "{}",
                json!({"operation":receipt.operation.to_string(),"first":receipt.first.to_string(),"next":receipt.next.to_string(),
                "accepted":{"partition":receipt.accepted.partition.to_string(),"next_lsn":receipt.accepted.next_lsn.to_string()}})
            );
            return Ok(());
        }
        let c = &input["cursor"];
        let cursor = if c.is_null() {
            Cursor::default()
        } else {
            Cursor {
                index: decimal(&c["index"]),
                rows: decimal(&c["rows"]),
                previous: digest(&c["previous"]),
                done: c["done"].as_bool().unwrap(),
                source: Some(Source {
                    basis: digest(&c["basis"]),
                    schema: digest(&c["schema"]),
                }),
            }
        };
        let work = if input["action"] == "cancel" {
            client.prepare_cancel(&reference)?
        } else if let Some(b) = r["secondary"].as_object() {
            let second = Reference::new(
                &r["slot"].to_string(),
                decimal(&b["database"]),
                decimal(&b["schema"]),
                decimal(&b["table"]),
                SourceKind::Kv,
            )?;
            if input["action"] == "status" {
                client.prepare_status(&reference, Some(&second))?
            } else {
                client.prepare_read_pair(&reference, &second, &cursor)?
            }
        } else if input["action"] == "status" {
            client.prepare_status(&reference, None)?
        } else {
            client.prepare_read(&reference, &cursor)?
        };
        json!({"signed":work.save()})
    };
    println!("{out}");
    Ok(())
}
