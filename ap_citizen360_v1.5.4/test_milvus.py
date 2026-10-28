from pymilvus import connections, utility

try:
    print("Connecting to Milvus...")

    connections.connect(
        alias="default",
        host="10.96.172.30",
        port="8000"
    )

    print("âœ… Connected successfully")

    collections = utility.list_collections()
    print(f"Collections: {collections}")

    print("âœ… Milvus is responding normally")

except Exception as e:
    print("âŒ Connection failed")
    print(f"Error: {e}")