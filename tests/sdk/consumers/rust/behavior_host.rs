use serde_json::json;
use std::{env, fs};
use transit_client::{ClientConfig, Credential, Error, ErrorKind};
use transit_station_sdk::{
    behavior::{BehaviorError, Binding, FailurePolicy, Step, Turn},
    catalog::{Client, document::MutationProposal},
    logical::{Atom, Cell, CellValue, Descriptor, Field, ScalarType},
};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let [scenario, url, seed, file]: [String; 4] = env::args()
        .skip(1)
        .collect::<Vec<_>>()
        .try_into()
        .expect("scenario url seed binding");
    let binding = Binding::restore(&fs::read_to_string(file)?)?;
    assert_eq!(Binding::restore(&binding.save())?.save(), binding.save());
    let config = ClientConfig::growing(&url)?.with_timeout(10000)?;
    let credential = Credential::new(
        binding.connection().scope().resource().realm(),
        binding.principal,
        seed,
    )?;
    let mut client = Client::open(config, credential, binding.connection().clone(), None)?;
    let saved = binding.save();
    let sql = format!("INSERT INTO {} (id) VALUES ($1)", binding.table_name());
    let mut session = client.bind_behavior(binding)?;
    assert_eq!(session.progress()?.completed, 0);
    let expected: Vec<u8> = if scenario == "large" {
        vec![255; 1024]
    } else {
        (0..128).map(|i| (i * 31 + 7) as u8).collect()
    };
    let mut claim = None;
    let mut handle = |turn: &mut Turn<'_>| {
        assert!(claim.replace(turn.claim_turn()).is_none());
        assert_eq!(turn.kind(), "cast");
        assert_eq!(turn.body(), expected);
        assert_eq!(turn.get(b"value")?, None);
        turn.put(b"value", &expected)?;
        if scenario == "large" {
            for key in ["two", "three", "four", "five", "six"] {
                turn.put(key.as_bytes(), &expected)?;
            }
        }
        assert_eq!(turn.get(b"value")?.as_deref(), Some(expected.as_slice()));
        if scenario == "dispatch" {
            std::process::exit(86);
        }
        let datatype = Descriptor::Scalar(ScalarType::Int64);
        let atom = Atom::Signed(42);
        let key = vec![(
            Field {
                name: "id".into(),
                datatype: datatype.clone(),
                nullable: false,
                optional: false,
                max_characters: None,
            },
            Cell::Value(CellValue::Atom(atom.clone())),
        )];
        assert!(turn.read_table(&key)?.is_none());
        turn.table(&sql, &[Some((datatype, atom))])?;
        assert_eq!(turn.read_table(&key)?, Some(key));
        if scenario == "decision" || scenario == "exception" {
            for number in [13, 14] {
                let id = [number; 16];
                assert!(turn.document_head(id)?.is_none());
                let change = json!({"causal":{"replica":"2a".repeat(16),"sequence":"1","edits":[{
                    "object":{"replica":"00".repeat(16),"sequence":"0","ordinal":0},"field":"status",
                    "observed":[],"value":{"string":"handled"}
                }]}});
                let proposal = MutationProposal::new(id, 1, 0, change, 65536)?;
                if number == 13 {
                    turn.change_document(&proposal)?;
                } else {
                    turn.write_document(&proposal.prepare(None)?)?;
                }
                let head = turn.document_head(id)?.expect("staged Document");
                assert_eq!(
                    (head.document, head.revision, head.deleted_revision),
                    (id, 1, None)
                );
                if number == 14 {
                    turn.delete_document(&head)?;
                    assert_eq!(turn.document_head(id)?.unwrap().deleted_revision, Some(2));
                }
            }
        }
        turn.journal(b"handled")?;
        turn.emit(&expected)?;
        if matches!(scenario.as_str(), "stop" | "exception") {
            return Err(Error::new(ErrorKind::Handler, "application"));
        }
        if scenario == "poison" {
            assert_eq!(
                turn.get(&[1; 1025]).unwrap_err().code.as_deref(),
                Some("TablePayloadTooLarge")
            );
        }
        Ok(())
    };
    let mut result = Ok(Step::Recovering);
    for _ in 0..16 {
        if !matches!(result, Ok(Step::Recovering)) {
            break;
        }
        let policy = if scenario == "stop" {
            FailurePolicy::Stop
        } else {
            FailurePolicy::BlockInput
        };
        result = session.step(policy, &mut handle);
    }
    let claim = claim.expect("dispatched callback");
    let progress = session.progress()?;
    match scenario.as_str() {
        "stop" | "exception" => {
            match result {
                Err(BehaviorError::Definite(error)) => {
                    assert_eq!(error.kind, ErrorKind::Handler);
                    assert_eq!(error.phase, "application");
                }
                Err(BehaviorError::Uncertain {
                    binding,
                    claim_turn,
                    ..
                }) if scenario == "stop" => {
                    assert_eq!(binding.save(), saved);
                    assert_eq!(claim_turn, Some(claim));
                }
                other => panic!("Unexpected callback outcome: {other:?}"),
            }
            assert_eq!(progress.completed, 0);
            if scenario == "stop" {
                assert!(progress.pending.is_some());
            } else {
                assert!(progress.blocked);
            }
        }
        "poison" => {
            assert_eq!(result?, Step::Blocked);
            assert!(progress.blocked && progress.completed == 0);
        }
        _ => {
            assert_eq!(result?, Step::Committed);
            assert_eq!(progress.completed, 1);
        }
    }
    if scenario == "large" {
        assert_eq!(session.release_input(claim)?, session.release_input(claim)?);
    }
    Ok(())
}
