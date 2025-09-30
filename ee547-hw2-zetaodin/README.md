# EE547 Homework #2

**Name**: Zetaoding  
**USC Email**: zetaodin@usc.edu  

---

##  Repository Structure
```
ee547-hw2-zetaoding/
├── problem1/
│   ├── arxiv_server.py
│   ├── Dockerfile
│   ├── build.sh
│   ├── run.sh
│   ├── test.sh
│   └── sample_data/
│       └── papers.json
├── problem2/
│   ├── train_embeddings.py
│   ├── Dockerfile
│   ├── build.sh
│   ├── run.sh
│   └── requirements.txt
├── problem3/
│   ├── aws_inspector.py
│   ├── requirements.txt
│   └── test.sh
└── README.md
```

---

##  Problem 1: HTTP Service
- **Files**: `arxiv_server.py`, `Dockerfile`, `build.sh`, `run.sh`, `test.sh`  
- **Description**: Implements a Flask-based HTTP service for querying paper metadata.  
- **Run Instructions**:
  ```bash
  cd problem1
  ./build.sh
  ./run.sh
  ./test.sh
  ```
- **Notes**: Uses the provided sample data in `sample_data/papers.json`.  

---

##  Problem 2: Embeddings
- **Files**: `train_embeddings.py`, `Dockerfile`, `build.sh`, `run.sh`, `requirements.txt`  
- **Description**: Train a PyTorch-based embedding model on the dataset from HW1 Problem 2 output.  
- **Run Instructions**:
  ```bash
  cd problem2
  ./build.sh
  ./run.sh
  ```
- **Assumptions**:  
  - Input format follows HW1 Problem 2.  
  - The embedding model is a simple feedforward network (details in `train_embeddings.py`).  

---

##  Problem 3: AWS Resource Inspector
- **Files**: `aws_inspector.py`, `requirements.txt`, `test.sh`  
- **Description**: Python script that inspects AWS account resources (IAM users, EC2 instances, S3 buckets, security groups). Supports JSON and table output.  

### Run Instructions
```bash
cd problem3
pip install -r requirements.txt

# Run manually
python aws_inspector.py --region us-east-1 --format json
python aws_inspector.py --region us-east-1 --format table

# Run tests
chmod +x test.sh
./test.sh
```

### AWS Credentials
The script requires valid AWS credentials. Two supported methods:

**Method A: AWS CLI**  
```bash
aws configure
# Enter Access Key, Secret Key, region (us-east-1), and json format
```

**Method B: Environment Variables**  
```bash
export AWS_ACCESS_KEY_ID=your_key
export AWS_SECRET_ACCESS_KEY=your_secret
export AWS_DEFAULT_REGION=us-east-1
```

### Required Permissions
Attach the following minimum IAM policy to your user (from assignment spec):
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "sts:GetCallerIdentity",
        "iam:ListUsers",
        "iam:GetUser",
        "iam:ListAttachedUserPolicies",
        "ec2:DescribeInstances",
        "ec2:DescribeImages",
        "ec2:DescribeSecurityGroups",
        "s3:ListAllMyBuckets",
        "s3:GetBucketLocation",
        "s3:ListBucket"
      ],
      "Resource": "*"
    }
  ]
}
```

### Example Usage
```bash
python aws_inspector.py --region us-east-1 --format json --output result.json
python aws_inspector.py --region us-east-1 --format table
```

---

##  Submission Checklist
- [x] All Docker builds succeed (Problem 1 & 2).  
- [x] HTTP server responds correctly (Problem 1).  
- [x] Embedding training runs without error (Problem 2).  
- [x] AWS Inspector script authenticates and outputs correct JSON/table (Problem 3).  
- [x] `test.sh` scripts are executable (`chmod +x`).  
- [x] Repo follows required structure.  
